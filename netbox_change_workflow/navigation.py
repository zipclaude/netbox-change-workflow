# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin

from django.utils.translation import gettext_lazy as _

from netbox.plugins import PluginMenu, PluginMenuButton, PluginMenuItem

from .applications import uses_local_suppliers


def _item(model, text):
    return PluginMenuItem(
        link=f'plugins:netbox_change_workflow:{model}_list',
        link_text=text,
        permissions=[f'netbox_change_workflow.view_{model}'],
        buttons=(
            PluginMenuButton(
                link=f'plugins:netbox_change_workflow:{model}_add',
                title=_('Add'),
                icon_class='mdi mdi-plus-thick',
                permissions=[f'netbox_change_workflow.add_{model}'],
            ),
        ),
    )


menu = PluginMenu(
    label=_('Changes'),
    icon_class='mdi mdi-clipboard-check-outline',
    groups=(
        (_('Changes'), (
            PluginMenuItem(
                link='plugins:netbox_change_workflow:change_list',
                link_text=_('Changes'),
                permissions=['netbox_change_workflow.view_change'],
                buttons=(
                    PluginMenuButton(
                        link='plugins:netbox_change_workflow:change_add',
                        title=_('Add'),
                        icon_class='mdi mdi-plus-thick',
                        permissions=['netbox_change_workflow.add_change'],
                    ),
                ),
            ),
            PluginMenuItem(
                link='plugins:netbox_change_workflow:changeobject_list',
                link_text=_('Linked objects'),
                permissions=['netbox_change_workflow.view_changeobject'],
            ),
        )),
        (_('Applications'), (
            _item('application', _('Applications')),
            _item('applicationinstallation', _('Installations')),
            # not shown when the suppliers are in the table of another plugin
            *((_item('supplier', _('Suppliers')),) if uses_local_suppliers() else ()),
        )),
        (_('Configuration'), (
            PluginMenuItem(
                link='plugins:netbox_change_workflow:changetemplate_list',
                link_text=_('Change templates'),
                permissions=['netbox_change_workflow.view_changetemplate'],
            ),
            PluginMenuItem(
                link='plugins:netbox_change_workflow:templatequestion_list',
                link_text=_('Template questions'),
                permissions=['netbox_change_workflow.view_templatequestion'],
            ),
            PluginMenuItem(
                link='plugins:netbox_change_workflow:checklisttemplateitem_list',
                link_text=_('Checklist template items'),
                permissions=['netbox_change_workflow.view_checklisttemplateitem'],
            ),
            PluginMenuItem(
                link='plugins:netbox_change_workflow:choicelist_list',
                link_text=_('Choice lists'),
                permissions=['netbox_change_workflow.view_choicelist'],
            ),
            PluginMenuItem(
                link='plugins:netbox_change_workflow:evidencevalidator_list',
                link_text=_('Evidence validators'),
                permissions=['netbox_change_workflow.view_evidencevalidator'],
            ),
        )),
    ),
)
