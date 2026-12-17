# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin
"""Pure rules: conditions, secret filter, evidence validators (no database)."""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase, override_settings

from netbox_change_workflow import conditions, secret_filter, validators

HOSTNAME = r'[a-z]{2}\d{2}(?:srv|vm|sw)[a-z][a-z0-9]+(?:-?\d{2})?'  # example naming standard


def plugin_config(**values):
    """Override this plugin's settings only (other plugins, e.g. netbox-branching, read theirs)."""
    return override_settings(PLUGINS_CONFIG={**settings.PLUGINS_CONFIG, 'netbox_change_workflow': {
        'role_groups': {}, 'evidence_validators': {}, 'secret_patterns': [],
        'secret_reference_words': ['in', 'see', 'vault*', 'ref*'], **values}})


class ConditionTests(SimpleTestCase):
    answers = {'B10': 'Yes', 'D7': 'None', 'B5': '', 'E2': ['Veeam', 'Acronis'], 'A2': {'id': 1, 'display': 'X'}}

    def test_evaluate(self):
        for condition, expected in (
            ('B10 = Yes', True), ('B10 = No', False), ('D7 ≠ None', False), ('D7 != VPN', True),
            ('B5 empty', True), ('B5 not empty', False), ('B5 vuoto', True), ('B5 non vuoto', False),
            ('E2 = Acronis', True), ('A2 = X', True),
            # unanswered: "=" and "≠" false, "empty" true
            ('Z9 = Yes', False), ('Z9 ≠ Yes', False), ('Z9 empty', True),
        ):
            with self.subTest(condition):
                self.assertIs(conditions.evaluate(condition, self.answers), expected)

    def test_not_evaluable(self):
        for condition in ('', 'no service users', 'B10 Yes'):
            self.assertIsNone(conditions.evaluate(condition, self.answers))
            self.assertFalse(conditions.is_evaluable(condition))

    def test_referenced_code(self):
        self.assertEqual(conditions.referenced_code('E1 = Yes'), 'E1')
        self.assertEqual(conditions.referenced_code('B5 not empty'), 'B5')


@plugin_config()
class SecretFilterTests(SimpleTestCase):
    def test_secrets_detected(self):
        for text in ('password: Secret123!', 'password: invalid99', 'pwd=abc', 'API_KEY = 1234abcd', 'nbt_ABCDEFGH1234.xyz',
                     '-----BEGIN OPENSSH PRIVATE KEY-----', 'AKIAABCDEFGHIJKLMNOP', 'glpat-abcdefghijklmnop1234'):
            with self.subTest(text):
                self.assertTrue(secret_filter.looks_like_secret(text))
                with self.assertRaises(ValidationError):
                    secret_filter.check(text)

    def test_references_allowed(self):
        for text in ('Password: in the vault, entry web01', 'token: see the password manager', 'Passwordless login',
                     'password: vaultwarden entry 12', 'the password is in the vault', ''):
            with self.subTest(text):
                self.assertFalse(secret_filter.looks_like_secret(text))

    @plugin_config(secret_reference_words=['nel', 'vedi', 'rif*'])
    def test_reference_words(self):
        self.assertFalse(secret_filter.looks_like_secret('password: vedi cassaforte, voce 12'))
        self.assertFalse(secret_filter.looks_like_secret('token: riferimento 42'))
        self.assertTrue(secret_filter.looks_like_secret('password: in the vault'))

    @plugin_config(secret_patterns=[r'\bPIN \d{4}\b'])
    def test_extra_patterns(self):
        self.assertTrue(secret_filter.looks_like_secret('PIN 1234'))


@plugin_config(evidence_validators={'hostname': {'pattern': HOSTNAME, 'message': 'bad name'}})
class EvidenceValidatorTests(TestCase):
    def test_full_match(self):
        for name, valid in (
            ('ab01srvweb', True), ('ab01vmdb-01', True), ('cd12swcore07', True),
            ('ab01web', False), ('AB01srvweb', False), ('ab01srvweb!', False), ('xab01srvweb', False),
            (' ab01srvweb ', True),  # surrounding blanks are ignored
        ):
            with self.subTest(name):
                if valid:
                    validators.validate('hostname', name)
                else:
                    with self.assertRaisesMessage(ValidationError, 'bad name'):
                        validators.validate('hostname', name)

    def test_no_validator(self):
        validators.validate('', 'anything')

    def test_unknown_validator(self):
        with self.assertRaises(ValidationError):
            validators.validate('missing', 'x')
