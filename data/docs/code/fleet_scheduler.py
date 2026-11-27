"""Fleet scheduler for Atlas robots.

Assigns transport jobs to robots and decides when robots must go charge.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

# Below this state of charge a robot stops accepting jobs and drives to a Dock Station.
# Raised from 0.15 after INC-2026-031 (see PR #482).
LOW_BATTERY_THRESHOLD = 0.20

# Robots return to work once charged above this level.
RESUME_THRESHOLD = 0.80

# Never assign a job whose estimated energy use would leave less than this margin.
JOB_ENERGY_MARGIN = 0.05


class RobotState(Enum):
    IDLE = "idle"
    BUSY = "busy"
    CHARGING = "charging"
    FAULT = "fault"


@dataclass
class Robot:
    robot_id: str
    model: str  # "Atlas-R1" or "Atlas-R2"
    state_of_charge: float  # 0.0 - 1.0
    state: RobotState = RobotState.IDLE
    position: tuple[float, float] = (0.0, 0.0)


@dataclass
class Job:
    job_id: str
    pickup: tuple[float, float]
    dropoff: tuple[float, float]
    payload_kg: float
    priority: int = 0


@dataclass
class Scheduler:
    robots: list[Robot] = field(default_factory=list)

    def needs_charge(self, robot: Robot) -> bool:
        return robot.state_of_charge < LOW_BATTERY_THRESHOLD

    def can_resume(self, robot: Robot) -> bool:
        return robot.state == RobotState.CHARGING and robot.state_of_charge >= RESUME_THRESHOLD

    def estimate_energy(self, robot: Robot, job: Job) -> float:
        """Rough share of battery a job will use, based on distance and payload."""
        distance = _distance(robot.position, job.pickup) + _distance(job.pickup, job.dropoff)
        per_metre = 0.00012 if robot.model == "Atlas-R1" else 0.00018
        payload_factor = 1 + job.payload_kg / (300 if robot.model == "Atlas-R1" else 1000)
        return distance * per_metre * payload_factor

    def assign(self, job: Job) -> Robot | None:
        candidates = []
        for robot in self.robots:
            if robot.state != RobotState.IDLE or self.needs_charge(robot):
                continue
            remaining = robot.state_of_charge - self.estimate_energy(robot, job)
            if remaining < LOW_BATTERY_THRESHOLD + JOB_ENERGY_MARGIN:
                continue
            candidates.append((_distance(robot.position, job.pickup), robot))
        if not candidates:
            return None
        _, best = min(candidates, key=lambda pair: pair[0])
        best.state = RobotState.BUSY
        return best

    def tick(self) -> list[str]:
        """Send low robots to charge and release charged ones. Returns robot ids sent to charge."""
        sent = []
        for robot in self.robots:
            if robot.state == RobotState.IDLE and self.needs_charge(robot):
                robot.state = RobotState.CHARGING
                sent.append(robot.robot_id)
            elif self.can_resume(robot):
                robot.state = RobotState.IDLE
        return sent


def _distance(a: tuple[float, float], b: tuple[float, float]) -> float:
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5
