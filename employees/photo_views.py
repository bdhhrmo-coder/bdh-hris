"""Part 1d: upload, remove and serve profile photos (rules in employees/photos.py)."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from . import photos
from .models import Employee, EmployeePhoto
from .permissions import get_acting_employee


@login_required
@require_POST
def my_photo(request):
    me = get_acting_employee(request.user)
    if me is None:
        raise PermissionDenied
    if request.POST.get("remove"):
        if photos.remove_photo(me):
            messages.success(request, "Your photo was removed.")
    else:
        try:
            photos.set_photo(me, request.FILES.get("photo"), request.user)
            messages.success(request, "Your photo was saved.")
        except ValidationError as e:
            messages.error(request, " ".join(e.messages) + " Nothing was changed.")
    nxt = request.POST.get("next", "")  # Settings page (homepage Stage 1) comes back to itself
    if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}):
        return redirect(nxt)
    return redirect("employees:my_profile_edit_request")


@login_required
@require_POST
def remove_photo(request, pk):
    employee = get_object_or_404(Employee, pk=pk)
    if not photos.may_remove(get_acting_employee(request.user), employee):
        raise PermissionDenied
    if photos.remove_photo(employee):
        messages.success(request, f"The photo of {employee.full_name} was removed.")
    nxt = request.POST.get("next", "")
    if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}):
        return redirect(nxt)
    return redirect("employees:employee_detail", pk)


@login_required
def photo_image(request, pk):
    employee = get_object_or_404(Employee, pk=pk)
    if not photos.may_view(get_acting_employee(request.user), employee):
        raise PermissionDenied
    photo = EmployeePhoto.objects.filter(employee=employee).first()
    if photo is None or not photo.file or not photo.file.storage.exists(photo.file.name):
        raise Http404
    response = FileResponse(photo.file.open("rb"), content_type="image/jpeg")
    response["Cache-Control"] = "private, max-age=300"
    response["X-Content-Type-Options"] = "nosniff"
    return response
