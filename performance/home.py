"""Home card "Performance tasks" (menu plan approved 2026-11-25): shown only
while something waits for the person. Never for ICTU Staff or the System
Administrator (owner decision 2026-11-26)."""

from accounts.models import RoleAssignment as R


def todo(acting):
    if acting is None or acting.has_role(R.ICTU_STAFF) or acting.has_role(R.SYSTEM_ADMINISTRATOR):
        return []
    from . import raters, results
    from .models import DevPlan

    items = []
    n = raters.tasks_for(acting).count()
    if n:
        items.append((f"{n} rating form(s) to fill in", "/performance/tasks/"))
    peers = raters.peers_to_finalize(acting)
    if peers:
        items.append((f"{len(peers)} employee(s) waiting for their peers to be picked", "/performance/tasks/"))
    forms = results.cosp_forms_waiting(acting)
    if forms:
        items.append((f"{len(forms)} COSP Performance Form(s)", "/performance/tasks/"))
    plans = DevPlan.objects.filter(period__employee=acting, status=DevPlan.DRAFT, sent_at__isnull=False)
    if plans.exists():
        items.append(("Development plan to answer", f"/performance/plans/{plans.first().period_id}/"))
    return items


def _has_supervising_role(acting):
    """Supervisor, AO or COH lines in force (incl. OIC): only they can have peers to pick or COSP forms."""
    return acting.active_role_assignments(viewing=True).filter(
        role__in=[R.SUPERVISOR, R.ADMINISTRATIVE_OFFICER, R.CHIEF_OF_HOSPITAL]).exists()


def menu_counts(acting, today=None):
    """Count bubbles for the Performance menu (Round 1 issue 8; Decision 6A, owner 2026-12-02). Worked out once
    per page, and the costly loops (peers to pick, COSP forms) only for people who hold a Supervisor, AO or COH
    line. Each count is only what is assigned to that person, so OIC and area scope follow automatically.

    My Rating Tasks = open rating forms + employees whose peers I pick + COSP forms I fill.
    Development Plans = plans sent to me to answer + check-ins I must record (date passed, not recorded).
    Performance Deductions = incidents about me waiting for my explanation."""
    from django.utils import timezone

    from . import raters, results
    from .models import Deduction, DevCheckin, DevPlan

    if acting is None or acting.has_role(R.ICTU_STAFF) or acting.has_role(R.SYSTEM_ADMINISTRATOR):
        return {}
    today = today or timezone.localdate()
    tasks = raters.tasks_for(acting).count()
    if _has_supervising_role(acting):
        tasks += len(raters.peers_to_finalize(acting)) + len(results.cosp_forms_waiting(acting))
    plans = DevPlan.objects.filter(period__employee=acting, status=DevPlan.DRAFT, sent_at__isnull=False).count()
    plans += (DevCheckin.objects.filter(goal__plan__supervisor=acting, goal__plan__status=DevPlan.AGREED,
                                        status=DevCheckin.PLANNED, planned_on__lt=today)
              .values("goal__plan", "planned_on").distinct().count())
    incidents = Deduction.objects.filter(employee=acting, status=Deduction.VALIDATED, explanation="").count()
    return {"performance:tasks": tasks, "performance:plans": plans, "performance:incidents": incidents}
