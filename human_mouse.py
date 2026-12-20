"""
human_mouse.py — Human-Like Mouse Movement
===========================================
Implements the WindMouse algorithm for physics-based cursor movement,
Fitts's Law for speed scaling, target overshoot with micro-corrections,
and log-normal delay distributions.
"""

import math
import random
import time
from input_sender import get_cursor_pos, set_cursor_pos, get_screen_size, mouse_down, mouse_up


# ── WindMouse Algorithm ────────────────────────────────────────────────

def wind_mouse_path(start_x, start_y, end_x, end_y,
                    gravity=9.0, wind=3.0, min_wait=2, max_wait=10,
                    max_step=15.0, target_area=8.0):
    """
    WindMouse algorithm — generates a human-like cursor trajectory.

    The cursor is modeled as a particle influenced by:
    - Gravity: constant pull toward the target (increases as you get closer)
    - Wind: random perturbations creating organic wobble
    - Inertia: velocity carries forward for smooth curves
    - Damping: speed decreases near target for precise landing

    Args:
        start_x, start_y: Starting position.
        end_x, end_y: Target position.
        gravity: Pull strength toward target (higher = more direct path).
        wind: Random perturbation strength (higher = more wobble).
        min_wait, max_wait: Frame delay range in ms (controls movement speed).
        max_step: Maximum pixel distance per step.
        target_area: Distance threshold to switch to precise mode.

    Returns:
        List of (x, y, delay_ms) tuples representing the path.
    """
    path = []

    # Current velocity
    vel_x = 0.0
    vel_y = 0.0

    # Wind velocity (smoothed random force)
    wind_x = 0.0
    wind_y = 0.0

    current_x = float(start_x)
    current_y = float(start_y)

    sqrt2 = math.sqrt(2)
    sqrt3 = math.sqrt(3)
    sqrt5 = math.sqrt(5)

    initial_dist = math.hypot(end_x - start_x, end_y - start_y)
    if initial_dist < 2.5:
        path.append((end_x, end_y, 0))
        return path

    # Bound max steps to avoid any CPU spike or infinite oscillation
    max_steps = max(100, int(initial_dist * 2.5))
    step_count = 0

    while step_count < max_steps:
        step_count += 1
        dist = math.hypot(end_x - current_x, end_y - current_y)

        # Within 2.5px radius, snap directly to target to avoid jitter
        if dist < 2.5:
            break

        # Wind: random force, smoothed over time
        wind_mag = min(wind, dist)
        if dist >= target_area:
            # Far from target: apply random wind
            wind_x = wind_x / sqrt3 + (random.random() * 2 - 1) * wind_mag / sqrt5
            wind_y = wind_y / sqrt3 + (random.random() * 2 - 1) * wind_mag / sqrt5
        else:
            # Close to target: reduce wind, damp max step proportionally
            wind_x /= sqrt2
            wind_y /= sqrt2
            max_step = max(1.5, min(max_step * 0.7, dist * 0.6))

        # Gravity: pull toward target, stronger when closer
        grav_mag = min(gravity, dist)
        vel_x += wind_x + grav_mag * (end_x - current_x) / dist
        vel_y += wind_y + grav_mag * (end_y - current_y) / dist

        # Clamp velocity to max step
        vel_mag = math.hypot(vel_x, vel_y)
        if vel_mag > max_step:
            random_dist = max_step / 2.0 + random.random() * max_step / 2.0
            vel_x = vel_x / vel_mag * random_dist
            vel_y = vel_y / vel_mag * random_dist

        # Update position
        current_x += vel_x
        current_y += vel_y

        # Calculate frame delay (slower near start and end, faster in middle)
        normalized_dist = dist / max(initial_dist, 1)
        speed_factor = 4 * normalized_dist * (1 - normalized_dist) + 0.2
        delay = max_wait - (max_wait - min_wait) * speed_factor
        delay = max(min_wait, min(max_wait, delay))

        path.append((round(current_x), round(current_y), delay))

    # Ensure we end exactly at the target
    path.append((end_x, end_y, 0))

    return path


def move_human(target_x, target_y, speed=1.0):
    """
    Move the cursor from current position to target using WindMouse.

    Args:
        target_x, target_y: Target screen coordinates.
        speed: Speed multiplier (0.5 = half speed/slower, 2.0 = double speed/faster).
    """
    speed = max(0.1, float(speed))
    start_x, start_y = get_cursor_pos()
    dist = math.hypot(target_x - start_x, target_y - start_y)

    if dist < 3:
        # Already at target, just set position directly
        set_cursor_pos(target_x, target_y)
        return

    # Scale parameters based on distance
    gravity = 9.0
    wind = 3.0
    max_step = max(5.0, min(25.0, dist / 10.0))

    path = wind_mouse_path(
        start_x, start_y, target_x, target_y,
        gravity=gravity, wind=wind,
        min_wait=2, max_wait=max(5, int(10 / speed)),
        max_step=max_step, target_area=max(5.0, dist * 0.05)
    )

    for px, py, delay_ms in path:
        set_cursor_pos(px, py)
        if delay_ms > 0:
            time.sleep(delay_ms / 1000.0 / speed)


def move_with_overshoot(target_x, target_y, overshoot_chance=0.3, speed=1.0):
    """
    Move to target with optional overshoot + micro-correction.

    Only triggers overshoot for movements with distance >= 30px to maintain
    natural hand motion without micro-jittering on small clicks.

    Args:
        target_x, target_y: Target coordinates.
        overshoot_chance: Probability of overshoot (0.0-1.0).
        speed: Movement speed multiplier.
    """
    speed = max(0.1, float(speed))
    start_x, start_y = get_cursor_pos()
    dist = math.hypot(target_x - start_x, target_y - start_y)

    if random.random() < overshoot_chance and dist >= 30:
        # Calculate overshoot direction and magnitude
        overshoot_px = random.randint(3, max(4, min(12, int(dist * 0.05))))

        dx = (target_x - start_x) / dist
        dy = (target_y - start_y) / dist

        overshoot_x = int(target_x + dx * overshoot_px + random.randint(-2, 2))
        overshoot_y = int(target_y + dy * overshoot_px + random.randint(-2, 2))

        # Clamp to screen
        screen_w, screen_h = get_screen_size()
        overshoot_x = max(0, min(screen_w - 1, overshoot_x))
        overshoot_y = max(0, min(screen_h - 1, overshoot_y))

        # Move to overshoot point
        move_human(overshoot_x, overshoot_y, speed=speed)

        # Brief pause (human recognition of overshoot)
        time.sleep(random.uniform(0.02, 0.05))

        # Corrective micro-movement to actual target
        move_human(target_x, target_y, speed=speed * 0.8)
    else:
        move_human(target_x, target_y, speed=speed)


# ── Fitts's Law ────────────────────────────────────────────────────────

def fitts_law_duration(distance, target_width=10, a=0.1, b=0.15):
    """
    Calculate movement duration based on Fitts's Law.

    Larger/closer targets = faster movement.
    Smaller/farther targets = slower, more careful movement.

    T = a + b * log2(1 + D/W)

    Args:
        distance: Distance to target in pixels.
        target_width: Width of the clickable target area.
        a: Intercept (base reaction time).
        b: Slope (movement time per bit of difficulty).

    Returns:
        Duration in seconds.
    """
    if target_width <= 0:
        target_width = 10
    if distance <= 0:
        return a
    return a + b * math.log2(1 + distance / target_width)


# ── Timing Distributions ──────────────────────────────────────────────

def lognormal_delay(base_seconds, sigma=0.2):
    """
    Generate a delay using log-normal distribution.

    Why log-normal instead of Gaussian?
    1. Human reaction times ARE log-normally distributed (proven by research)
    2. Always positive (no negative delays)
    3. Positively skewed (occasional longer pauses = natural hesitation)
    4. FFT/autocorrelation analysis CANNOT detect periodicity in log-normal sequences

    Args:
        base_seconds: The center/median delay.
        sigma: Shape parameter (higher = more variance). 0.2 = subtle, 0.4 = noticeable.

    Returns:
        Randomized delay in seconds.
    """
    if base_seconds <= 0:
        return 0.05
    delay = random.lognormvariate(math.log(base_seconds), sigma)
    # Cap at 3x base to avoid extreme outliers
    return max(0.05, min(delay, base_seconds * 3))


def gaussian_jitter(x, y, radius):
    """
    Apply 2D Gaussian jitter to coordinates.

    Clicks cluster naturally near the center with decreasing density outward.
    Uses radius/3 as sigma so ~99.7% of clicks fall within the radius.

    Args:
        x, y: Center coordinates.
        radius: Maximum jitter radius in pixels. 0 = no jitter.

    Returns:
        (jittered_x, jittered_y) as integers.
    """
    if radius <= 0:
        return x, y

    sigma = radius / 3.0
    jx = int(round(random.gauss(x, sigma)))
    jy = int(round(random.gauss(y, sigma)))

    # Clamp to screen bounds
    screen_w, screen_h = get_screen_size()
    jx = max(0, min(screen_w - 1, jx))
    jy = max(0, min(screen_h - 1, jy))

    return jx, jy


def drag_with_curve(start_x, start_y, end_x, end_y, speed=1.0, duration_sec=None):
    """
    Simulate a realistic human touch-and-drag gesture.
    1. Moves cursor to start position.
    2. Pauses briefly (touch contact).
    3. Presses mouse down.
    4. Drags smoothly along WindMouse path to end position.
    5. Pauses briefly at end position.
    6. Releases mouse up. Guaranteed via try...finally block.
    """
    if duration_sec is not None and duration_sec > 0:
        speed = max(0.1, 0.35 / float(duration_sec))

    move_with_overshoot(start_x, start_y, overshoot_chance=0.15, speed=speed)
    time.sleep(random.uniform(0.06, 0.12))

    dist = math.hypot(end_x - start_x, end_y - start_y)
    max_step = max(8.0, min(30.0, dist / 15.0))
    path = wind_mouse_path(
        start_x, start_y, end_x, end_y,
        gravity=9.0, wind=2.0,
        min_wait=2, max_wait=max(4, int(8 / max(0.1, speed))),
        max_step=max_step, target_area=max(5.0, dist * 0.05)
    )

    try:
        mouse_down(start_x, start_y, button="left")
        time.sleep(random.uniform(0.08, 0.14))

        for px, py, delay_ms in path:
            set_cursor_pos(px, py)
            if delay_ms > 0:
                time.sleep(delay_ms / 1000.0 / max(0.1, speed))

        time.sleep(random.uniform(0.08, 0.14))
    finally:
        mouse_up(end_x, end_y, button="left")
        time.sleep(random.uniform(0.05, 0.10))


