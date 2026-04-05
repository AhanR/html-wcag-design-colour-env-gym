# 🎨 DesignGuard: Verifiable RL Environment for UI/UX Integrity

## 1. System Architecture Overview
The system follows the **OpenEnv** client-server model. The **Environment** acts as a headless browser-based "Judge," and the **Agent** acts as a "Designer" attempting to optimize a layout based on strict design tokens and compositional heuristics.



---

## 2. Environment Specifications (`env_config.py`)

The environment is a Dockerized Playwright instance that renders HTML/Tailwind snippets and returns a multi-dimensional reward vector.

### **Observation Space**
The agent receives a `State` object containing:
* **DOM Tree:** Simplified JSON of element tags, classes, and hierarchy.
* **Accessibility Tree:** Semantic roles and ARIA attributes.
* **Bounding Boxes:** `{x, y, width, height}` for every visible element.
* **Design Tokens:** The "Source of Truth" (Brand Colors, Spacing Scale, Typography).

### **Action Space**
The agent outputs a `DesignAction`:
* **Type:** `REFACTOR_HTML` | `ADJUST_CSS` | `INJECT_ACCESSIBILITY`.
* **Payload:** The updated code string or specific diff.

---

## 3. Evaluation Parameters (The Reward Function)

To ensure the "looks" are mathematically sound, the reward $R$ is calculated as:
$$R = (w_1 \cdot R_{branding}) + (w_2 \cdot R_{spacing}) + (w_3 \cdot R_{a11y}) + (w_4 \cdot R_{composition})$$

### **A. Branding & Token Adherence ($R_{branding}$)**
* **Color Delta:** Calculated using the CIELAB $\Delta E^*$ formula. Penalty if a color is $>2.0$ distance from the brand palette.
* **Font Inventory:** Binary check. Are non-approved Google Fonts or system fonts present?
* **Logo Safety:** A "Clear Space" check. No element bounding boxes may intersect the `logo-container` coordinates plus a $24px$ buffer.

### **B. The 8pt Grid & Spacing ($R_{spacing}$)**
* **Hard Constraint:** All `padding`, `margin`, and `gap` values must be multiples of $8$ (e.g., $8, 16, 24, 32, 48, 64$).
* **Reward Logic:** * $+1.0$ if $100\%$ compliant.
    * $-0.1$ per "odd" pixel value (e.g., `mt-[13px]`).
* **Vertical Rhythm:** Check if the $line\text{-}height + margin\text{-}bottom$ of text blocks creates a consistent baseline.

### **C. Compositional Balance ($R_{composition}$)**
* **Quadrant Density:** The screen is divided into a $3 \times 3$ grid. 
    * **Rule:** Visual weight (non-white pixels) must not exceed a $60/40$ ratio between the Left/Right or Top/Bottom halves unless a "Hero" layout is specified.
* **Overlap Check:** Recursive check of all leaf-node bounding boxes.
    * **Penalty:** High negative reward for any overlapping text-on-text or text-on-interactive elements.

### **D. Semantic Accessibility ($R_{a11y}$)**
* **Tool:** Automated `axe-core` scan.
* **Parameters:**
    * `color-contrast`: Minimum $4.5:1$ for normal text.
    * `button-name`: All buttons must have inner text or `aria-label`.
    * `image-alt`: All `<img>` tags must have an `alt` attribute.

---

## 4. Agent Logic (`agent_protocol.py`)

The Agent operates in a **Chain-of-Thought (CoT)** loop:

1.  **Analyze Observation:** "The current layout has a contrast ratio of $3.2:1$ on the CTA button and the spacing is using $10px$ instead of $8px$."
2.  **Propose Changes:** "I will update the button class to `bg-brand-primary` and change `mt-2.5` to `mt-2` (8px)."
3.  **Execute Action:** Send the updated HTML to the OpenEnv `step()` function.
4.  **Evaluate Feedback:** Receive the new Reward. If $R < 0.95$, the agent must loop back to Step 1.