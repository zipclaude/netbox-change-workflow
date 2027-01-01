# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin

from django.contrib.contenttypes.models import ContentType

from netbox.plugins import PluginTemplateExtension

from .branching import main_schema
from .constants import LINKABLE_MODEL_LABELS, LINKABLE_MODELS
from .models import Change, ChangeObject

PANEL_LIMIT = 20


class LinkedChangesPanel(PluginTemplateExtension):
    """"Changes" panel on the pages of the objects that can be linked to a change."""
    models = LINKABLE_MODEL_LABELS

    def right_page(self):
        obj = self.context['object']
        user = self.context['request'].user
        if not user.has_perm('netbox_change_workflow.view_change'):
            return ''
        visible = Change.objects.restrict(user, 'view')
        object_type = ContentType.objects.get_for_model(obj)
        rows = {
            link.change_id: (link.change, link.get_role_display(), link.get_role_color())
            for link in ChangeObject.objects.filter(
                object_type=object_type, object_id=obj.pk, change__in=visible
            ).select_related('change')
        }
        if object_type.app_label == 'tenancy' and object_type.model == 'tenant':
            for change in visible.filter(tenant=obj).exclude(pk__in=rows.keys()):
                rows[change.pk] = (change, None, None)
        ordered = [rows[pk] for pk in sorted(rows, reverse=True)]
        field = next(f for f, (app, model) in LINKABLE_MODELS.items()
                     if (app, model) == (object_type.app_label, object_type.model))
        return self.render('netbox_change_workflow/inc/linked_changes_panel.html', extra_context={
            'linked_changes': ordered[:PANEL_LIMIT],
            'linked_total': len(ordered),
            'link_field': field,
            'is_tenant': object_type.model == 'tenant',
        })


class ApplicationsPanel(PluginTemplateExtension):
    """"Applications" panel on the virtual machines."""
    models = ['virtualization.virtualmachine']

    def right_page(self):
        from .views import installations
        user = self.context['request'].user
        if not user.has_perm('netbox_change_workflow.view_application'):
            return ''
        with main_schema():
            rows = list(installations(user).filter(
                virtual_machine_id=self.context['object'].pk).order_by('application__name'))
        return self.render('netbox_change_workflow/inc/applications_panel.html', extra_context={'installations': rows})


template_extensions = [LinkedChangesPanel, ApplicationsPanel]
