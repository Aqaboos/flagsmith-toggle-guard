"""Seed the disposable compose database through Flagsmith's Django models."""

import json
from django.db import transaction
from api_keys.models import MasterAPIKey
from environments.models import Environment
from features.models import Feature
from organisations.models import Organisation
from projects.models import Project

with transaction.atomic():
    organisation = Organisation.objects.create(name="Toggle Guard demo")
    project = Project.objects.create(name="Demo checkout", organisation=organisation)
    lab = Environment.objects.create(name="Incident rehearsal", project=project)
    sibling = Environment.objects.create(name="Comparison environment", project=project)
    for name in ("expedited_checkout", "unrelated_banner", "drift_probe", "replay_probe"):
        Feature.objects.create(name=name, project=project, default_enabled=True, initial_value="release-07")
    _, lab_key = MasterAPIKey.objects.create_key(name="Disposable lab", organisation=organisation)
    print(json.dumps({"project": project.id, "environment": lab.api_key,
                      "comparison_environment": sibling.api_key, "lab_key": lab_key}))
