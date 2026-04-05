# Copyright (c) Meta Platforms, Inc. and affiliates.
# All rights reserved.
#
# This source code is licensed under the BSD-style license found in the
# LICENSE file in the root directory of this source tree.

"""Html Design Agent Environment Client."""

from typing import Dict

from openenv.core import EnvClient
from openenv.core.client_types import StepResult
from openenv.core.env_server.types import State

from .models import HtmlDesignAgentAction, HtmlDesignAgentObservation


class HtmlDesignAgentEnv(
    EnvClient[HtmlDesignAgentAction, HtmlDesignAgentObservation, State]
):
    """
    Client for the Html Design Agent Environment.

    Maintains a persistent WebSocket connection to the environment server.
    Each client instance has its own dedicated session.

    Example:
        >>> env = await HtmlDesignAgentEnv.from_docker_image("openenv-html_design_agent")
        >>> result = await env.reset()
        >>> print(result.observation.task_id)
        >>> result = await env.step(HtmlDesignAgentAction(html="<html>...</html>"))
        >>> print(result.observation.reward_breakdown)
    """

    def _step_payload(self, action: HtmlDesignAgentAction) -> Dict:
        return {
            "html": action.html,
            "task_id": action.task_id,
        }

    def _parse_result(self, payload: Dict) -> StepResult[HtmlDesignAgentObservation]:
        obs_data = payload.get("observation", {})
        observation = HtmlDesignAgentObservation(
            task_id=obs_data.get("task_id", ""),
            current_html=obs_data.get("current_html", ""),
            design_tokens=obs_data.get("design_tokens", {}),
            reward_breakdown=obs_data.get("reward_breakdown", {}),
            violations=obs_data.get("violations", []),
            dom_summary=obs_data.get("dom_summary", ""),
            step_count=obs_data.get("step_count", 0),
            done=payload.get("done", False),
            reward=payload.get("reward"),
            metadata=obs_data.get("metadata", {}),
        )
        return StepResult(
            observation=observation,
            reward=payload.get("reward"),
            done=payload.get("done", False),
        )

    def _parse_state(self, payload: Dict) -> State:
        return State(
            episode_id=payload.get("episode_id"),
            step_count=payload.get("step_count", 0),
        )
