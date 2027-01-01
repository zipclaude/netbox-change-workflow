# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin

from django.urls import include, path

from utilities.urls import get_model_urls

from . import views

urlpatterns = (
    path('templates/', include(get_model_urls('netbox_change_workflow', 'changetemplate', detail=False))),
    path('templates/<int:pk>/', include(get_model_urls('netbox_change_workflow', 'changetemplate'))),
    path('template-items/', include(get_model_urls('netbox_change_workflow', 'checklisttemplateitem', detail=False))),
    path('template-items/<int:pk>/', include(get_model_urls('netbox_change_workflow', 'checklisttemplateitem'))),
    path('changes/', include(get_model_urls('netbox_change_workflow', 'change', detail=False))),
    path('changes/<int:pk>/', include(get_model_urls('netbox_change_workflow', 'change'))),
    path('change-objects/', include(get_model_urls('netbox_change_workflow', 'changeobject', detail=False))),
    path('change-objects/<int:pk>/', include(get_model_urls('netbox_change_workflow', 'changeobject'))),
    path('evidence-validators/', include(get_model_urls('netbox_change_workflow', 'evidencevalidator', detail=False))),
    path('evidence-validators/<int:pk>/', include(get_model_urls('netbox_change_workflow', 'evidencevalidator'))),
    path('choice-lists/', include(get_model_urls('netbox_change_workflow', 'choicelist', detail=False))),
    path('choice-lists/<int:pk>/', include(get_model_urls('netbox_change_workflow', 'choicelist'))),
    path('choice-list-items/', include(get_model_urls('netbox_change_workflow', 'choicelistitem', detail=False))),
    path('choice-list-items/<int:pk>/', include(get_model_urls('netbox_change_workflow', 'choicelistitem'))),
    path('questions/', include(get_model_urls('netbox_change_workflow', 'templatequestion', detail=False))),
    path('questions/<int:pk>/', include(get_model_urls('netbox_change_workflow', 'templatequestion'))),
    path('applications/', include(get_model_urls('netbox_change_workflow', 'application', detail=False))),
    path('applications/<int:pk>/', include(get_model_urls('netbox_change_workflow', 'application'))),
    path('application-installations/', include(get_model_urls('netbox_change_workflow', 'applicationinstallation', detail=False))),
    path('application-installations/<int:pk>/', include(get_model_urls('netbox_change_workflow', 'applicationinstallation'))),
    path('suppliers/', include(get_model_urls('netbox_change_workflow', 'supplier', detail=False))),
    path('suppliers/<int:pk>/', include(get_model_urls('netbox_change_workflow', 'supplier'))),
    path('checklist-items/<int:pk>/update/', views.ChecklistItemUpdateView.as_view(), name='checklistitem_update'),
)
