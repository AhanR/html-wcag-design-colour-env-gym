"""
Inference Script – Html Design Agent
=====================================
MANDATORY env vars:
    API_BASE_URL        The OpenAI-compatible LLM endpoint.
    MODEL_NAME          Model identifier.
    HF_TOKEN / API_KEY  API key.
    LOCAL_IMAGE_NAME          Docker image name for the environment server.

Optional:
    HTML_DESIGN_AGENT_TASK   Run a single task instead of all three.
                              fix_contrast | fix_spacing | fix_accessibility

STDOUT FORMAT (machine-parsed by the hackathon harness):

    [START] task=<task> env=html_design_agent model=<model>
    [STEP]  step=<n> action=<summary> reward=<0.00> done=<true|false> error=<msg|null>
    [END]   success=<true|false> steps=<n> score=<0.000> rewards=<r1,r2,...>

Rules:
  - One [START] + one [END] per task episode.
  - reward / score formatted to 2 / 3 decimal places respectively.
  - done / success are lowercase: true or false.
  - error is the violation summary or null.
"""

import asyncio
import json
import os
import textwrap
from typing import List, Optional

from openai import OpenAI

from html_design_agent import HtmlDesignAgentAction
from html_design_agent.client import HtmlDesignAgentEnv

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

LOCAL_IMAGE_NAME = os.getenv("LOCAL_IMAGE_NAME", "openenv-html_design_agent")
API_KEY            = os.getenv("HF_TOKEN") or os.getenv("API_KEY", "")
API_BASE_URL       = os.getenv("API_BASE_URL", "https://router.huggingface.co/v1")
MODEL_NAME         = os.getenv("MODEL_NAME", "Qwen/Qwen2.5-72B-Instruct")
BENCHMARK          = os.getenv("HTML_DESIGN_AGENT_BENCHMARK", "html_design_agent_v1")

ALL_TASKS    = ["level1_accessibility", "level2_spacing", "level3_contrast"]
SINGLE_TASK  = os.getenv("HTML_DESIGN_AGENT_TASK", "")  # leave blank to run all 3

MAX_STEPS          = 3
TEMPERATURE        = 0.3   # lower temp for more deterministic HTML edits
MAX_TOKENS         = 2048  # full HTML responses
SUCCESS_THRESHOLD  = 0.6  # score >= this → success

# ---------------------------------------------------------------------------
# Logging helpers (must match harness format exactly)
# ---------------------------------------------------------------------------

def log_start(task: str, env: str, model: str) -> None:
    print(f"[START] task={task} env={env} model={model}", flush=True)


def log_step(
    step: int,
    action: str,
    reward: float,
    done: bool,
    error: Optional[str],
) -> None:
    error_val = error if error else "null"
    print(
        f"[STEP] step={step} action={action!r} "
        f"reward={reward:.2f} done={str(done).lower()} error={error_val}",
        flush=True,
    )


def log_end(success: bool, steps: int, score: float, rewards: List[float]) -> None:
    rewards_str = ",".join(f"{r:.2f}" for r in rewards)
    print(
        f"[END] success={str(success).lower()} steps={steps} "
        f"score={score:.3f} rewards={rewards_str}",
        flush=True,
    )


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = textwrap.dedent("""
    You are a senior UI/UX engineer fixing HTML to comply with a strict design system.

    RULES – you MUST follow all of them:
    1. OUTPUT ONLY valid HTML. No markdown fences, no explanation, no prose.
    2. Use ONLY brand colours from the design tokens provided (palette section).
    3. ALL spacing values (padding, margin, gap) must be multiples of 8 px.
       Allowed values: 0, 4, 8, 16, 24, 32, 40, 48, 64, 96 px.
    4. ALL <img> elements must have a descriptive alt attribute.
    5. ALL <button> elements must have visible text or an aria-label.
    6. ALL visible <input> elements must have an associated <label for="…"> or aria-label.
    7. Text on white (#ffffff) background must be at least #1A1A2E or #646478.
       Never use greys lighter than #646478 for body text.
    8. Fix EVERY violation listed. Do not introduce new violations.
""").strip()


def _build_user_prompt(
    step: int,
    obs_task_id: str,
    design_tokens: dict,
    violations: List[str],
    reward_breakdown: dict,
    last_reward: float,
    current_html: str,
) -> str:
    violation_block = (
        "\n".join(f"  • {v}" for v in violations)
        if violations
        else "  (none – keep improving)"
    )
    breakdown_block = "\n".join(
        f"  {k}: {v:.3f}" for k, v in reward_breakdown.items()
    )
    tokens_block = json.dumps(
        {k: v for k, v in design_tokens.items() if k != "palette_rgb"},
        indent=2,
    )

    return textwrap.dedent(f"""
        STEP {step}  |  Task: {obs_task_id}  |  Last reward: {last_reward:.3f}

        DESIGN TOKENS:
        {tokens_block}

        REWARD BREAKDOWN (current):
        {breakdown_block if breakdown_block else "  (not yet evaluated)"}

        VIOLATIONS TO FIX:
        {violation_block}

        CURRENT HTML:
        {current_html}

        Output the corrected HTML (full document, no markdown):
    """).strip()


# ---------------------------------------------------------------------------
# LLM call
# ---------------------------------------------------------------------------

def get_model_html(
    client: OpenAI,
    step: int,
    obs,
    last_reward: float,
) -> str:
    user_prompt = _build_user_prompt(
        step=step,
        obs_task_id=obs.task_id,
        design_tokens=obs.design_tokens,
        violations=obs.violations,
        reward_breakdown=obs.reward_breakdown,
        last_reward=last_reward,
        current_html=obs.current_html,
    )
    try:
        completion = client.chat.completions.create(
            model=MODEL_NAME,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user",   "content": user_prompt},
            ],
            temperature=TEMPERATURE,
            max_tokens=MAX_TOKENS,
            stream=False,
        )
        text = (completion.choices[0].message.content or "").strip()
        # Strip markdown fences if the model wraps its output anyway
        if text.startswith("```"):
            lines = text.splitlines()
            text = "\n".join(
                l for l in lines if not l.startswith("```")
            ).strip()
        return text if text else obs.current_html
    except Exception as exc:
        print(f"[DEBUG] LLM request failed: {exc}", flush=True)
        return obs.current_html


# ---------------------------------------------------------------------------
# Single-task episode
# ---------------------------------------------------------------------------

async def run_episode(
    client: OpenAI,
    env: HtmlDesignAgentEnv,
    task_id: str,
) -> float:
    """Run one episode for *task_id*.  Returns normalised score in [0, 1]."""

    log_start(task=task_id, env=BENCHMARK, model=MODEL_NAME)

    rewards: List[float] = []
    steps_taken = 0
    score = 0.0
    success = False

    try:
        result = await env.reset()
        obs = result.observation
        last_reward = 0.0

        for step in range(1, MAX_STEPS + 1):
            if result.done:
                break

            html_out = get_model_html(client, step, obs, last_reward)

            result = await env.step(
                HtmlDesignAgentAction(html=html_out, task_id=task_id)
            )
            obs = result.observation

            reward = result.reward or 0.0
            done   = result.done
            error  = "; ".join(obs.violations[:3]) if obs.violations else None

            rewards.append(reward)
            steps_taken = step
            last_reward = reward

            # Compact action summary for the log line (no newlines)
            action_summary = f"html_len={len(html_out)} score={reward:.2f}"
            log_step(step=step, action=action_summary, reward=reward, done=done, error=error)

            if done:
                break

        score = max(rewards) if rewards else 0.0  # best single-step score
        success = score >= SUCCESS_THRESHOLD

    finally:
        log_end(success=success, steps=steps_taken, score=score, rewards=rewards)

    return score


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

async def main() -> None:
    client = OpenAI(base_url=API_BASE_URL, api_key=API_KEY)

    tasks = [SINGLE_TASK] if SINGLE_TASK else ALL_TASKS
    scores: List[float] = []

    for task_id in tasks:
        os.environ["HTML_DESIGN_AGENT_TASK"] = task_id

        env = await HtmlDesignAgentEnv.from_docker_image(LOCAL_IMAGE_NAME)
        try:
            score = await run_episode(client, env, task_id)
            scores.append(score)
        finally:
            try:
                await env.close()
            except Exception as e:
                print(f"[DEBUG] env.close() error: {e}", flush=True)

    overall = sum(scores) / len(scores) if scores else 0.0
    print(
        f"[SUMMARY] tasks={len(scores)} overall_score={overall:.3f} "
        f"per_task={','.join(f'{s:.3f}' for s in scores)}",
        flush=True,
    )


if __name__ == "__main__":
    asyncio.run(main())
