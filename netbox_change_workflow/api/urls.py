# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin

from netbox.api.routers import NetBoxRouter

from . import views

app_name = 'netbox_change_workflow'

router = NetBoxRouter()
router.register('templates', views.ChangeTemplateViewSet)
router.register('template-items', views.ChecklistTemplateItemViewSet)
router.register('changes', views.ChangeViewSet)
router.register('checklist-items', views.ChecklistItemViewSet)
router.register('approvals', views.ApprovalViewSet)
router.register('change-objects', views.ChangeObjectViewSet)
router.register('evidence-validators', views.EvidenceValidatorViewSet)
router.register('choice-lists', views.ChoiceListViewSet)
router.register('choice-list-items', views.ChoiceListItemViewSet)
router.register('questions', views.TemplateQuestionViewSet)
router.register('applications', views.ApplicationViewSet)
router.register('application-installations', views.ApplicationInstallationViewSet)
router.register('suppliers', views.SupplierViewSet)

urlpatterns = router.urls
