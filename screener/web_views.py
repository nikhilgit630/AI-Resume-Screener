"""Simple server-rendered dashboard for recruiters (Django templates, no JS framework)."""
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render

from . import services
from .models import ApiKey, Job


class JobForm(forms.Form):
    title = forms.CharField(max_length=200)
    description = forms.CharField(widget=forms.Textarea(attrs={"rows": 10}), label="Job description")


@login_required
def dashboard(request):
    form = JobForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        job = services.create_job(request.user, form.cleaned_data["title"], form.cleaned_data["description"])
        messages.success(request, "Job created. Now upload some resumes.")
        return redirect("job_detail", pk=job.pk)
    jobs = Job.objects.filter(owner=request.user)
    return render(request, "screener/dashboard.html", {"jobs": jobs, "form": form})


@login_required
def job_detail(request, pk):
    job = get_object_or_404(Job, pk=pk, owner=request.user)
    if request.method == "POST":
        files = request.FILES.getlist("files")
        for f in files[:20]:
            r = services.add_resume(job, f.name, f.read())
            if r.status == "failed":
                messages.error(request, f"{f.name}: {r.error}")
        messages.success(request, f"Processed {len(files[:20])} file(s).")
        return redirect("job_detail", pk=job.pk)
    return render(request, "screener/job_detail.html", {"job": job, "resumes": job.resumes.all()})


@login_required
def api_keys(request):
    new_key = None
    if request.method == "POST":
        if "revoke" in request.POST:
            ApiKey.objects.filter(user=request.user, pk=request.POST["revoke"]).update(revoked=True)
        else:
            _, new_key = ApiKey.create_for(request.user, request.POST.get("name") or "default")
    keys = ApiKey.objects.filter(user=request.user, revoked=False)
    return render(request, "screener/api_keys.html", {"keys": keys, "new_key": new_key})
