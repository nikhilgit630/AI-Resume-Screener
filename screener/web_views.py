"""Server-rendered dashboard for recruiters (Django templates + a little vanilla JS, no framework)."""
import csv

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.text import slugify
from django.views.decorators.http import require_POST

from . import services, stats
from .models import DEFAULT_SHORTLIST_THRESHOLD, ApiKey, Job


class JobForm(forms.Form):
    title = forms.CharField(max_length=200, widget=forms.TextInput(attrs={"placeholder": "e.g. Backend Engineer (Python/Django)"}))
    description = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 9, "placeholder": "Paste the full job description here…"}),
        label="Job description",
    )
    shortlist_threshold = forms.IntegerField(
        min_value=0, max_value=100, initial=DEFAULT_SHORTLIST_THRESHOLD, label="Shortlist at score",
        help_text="Candidates scoring at least this much are shortlisted. You can change it later.",
    )


class ThresholdForm(forms.Form):
    shortlist_threshold = forms.IntegerField(min_value=0, max_value=100)


@login_required
def dashboard(request):
    data = stats.overview(request.user)
    jobs = stats.jobs_with_counts(Job.objects.filter(owner=request.user))[:8]
    return render(request, "screener/dashboard.html", {**data, "jobs": jobs, "buckets": stats.BUCKETS})


@login_required
def jobs(request):
    form = JobForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        job = services.create_job(request.user, d["title"], d["description"], d["shortlist_threshold"])
        messages.success(request, "Job created. Now upload some resumes.")
        return redirect("job_detail", pk=job.pk)
    job_list = stats.jobs_with_counts(Job.objects.filter(owner=request.user))
    return render(request, "screener/jobs.html", {"jobs": job_list, "form": form,
                                                   "show_form": request.method == "POST" or "new" in request.GET})


@login_required
def job_detail(request, pk):
    job = get_object_or_404(Job, pk=pk, owner=request.user)
    if request.method == "POST":
        files = request.FILES.getlist("files")
        if not files:
            messages.error(request, "Pick at least one resume to upload.")
            return redirect("job_detail", pk=job.pk)
        failed = 0
        for f in files[:20]:
            r = services.add_resume(job, f.name, f.read())
            if r.status == "failed":
                failed += 1
                messages.error(request, f"{f.name}: {r.error}")
        done = len(files[:20]) - failed
        if done:
            messages.success(request, f"Scored {done} resume{'s' if done != 1 else ''}.")
        if len(files) > 20:
            messages.warning(request, f"Only the first 20 of {len(files)} files were processed.")
        return redirect("job_detail", pk=job.pk)

    resumes = list(job.resumes.all())
    counts = stats.resume_counts(job.resumes.all())
    return render(request, "screener/job_detail.html", {
        "job": job, "resumes": resumes, "counts": counts, "buckets": stats.BUCKETS,
    })


@login_required
@require_POST
def job_threshold(request, pk):
    job = get_object_or_404(Job, pk=pk, owner=request.user)
    form = ThresholdForm(request.POST)
    if form.is_valid():
        job.shortlist_threshold = form.cleaned_data["shortlist_threshold"]
        job.save(update_fields=["shortlist_threshold"])
        messages.success(request, f"Shortlist threshold set to {job.shortlist_threshold}.")
    else:
        messages.error(request, "Threshold must be a whole number from 0 to 100.")
    return redirect("job_detail", pk=job.pk)


@login_required
def job_export(request, pk):
    """CSV of a job's candidates, best first. ?bucket=shortlisted|review|rejected narrows it."""
    job = get_object_or_404(Job, pk=pk, owner=request.user)
    bucket = request.GET.get("bucket")
    qs = job.resumes.filter(status="done").order_by("-score")
    if bucket in ("shortlisted", "review", "rejected"):
        qs = stats.filter_bucket(qs, bucket)
    name = f"{slugify(job.title) or 'job'}-{bucket or 'all'}.csv"
    resp = HttpResponse(content_type="text/csv")
    resp["Content-Disposition"] = f'attachment; filename="{name}"'
    w = csv.writer(resp)
    w.writerow(["rank", "name", "email", "current_title", "years_experience", "score", "status",
                "skill_score", "similarity_score", "experience_score", "matched_skills", "missing_skills", "file"])
    for i, r in enumerate(qs, 1):
        p = r.profile or {}
        w.writerow([i, p.get("name", ""), p.get("email", ""), p.get("current_title", ""), p.get("years_experience", ""),
                    r.score, r.bucket, r.skill_score, r.similarity_score, r.experience_score,
                    "; ".join(r.matched_skills), "; ".join(r.missing_skills), r.filename])
    return resp


@login_required
def api_keys(request):
    new_key = None
    if request.method == "POST":
        if "revoke" in request.POST:
            ApiKey.objects.filter(user=request.user, pk=request.POST["revoke"]).update(revoked=True)
            messages.success(request, "Key revoked.")
        else:
            _, new_key = ApiKey.create_for(request.user, request.POST.get("name") or "default")
    keys = ApiKey.objects.filter(user=request.user, revoked=False)
    return render(request, "screener/api_keys.html", {"keys": keys, "new_key": new_key})
