# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin
"""Reading the plugin's PDF documents in tests (pypdf: a test dependency only)."""
import io
import re

from pypdf import PdfReader


def pdf_text(content):
    """The text of all pages, whitespace collapsed."""
    reader = PdfReader(io.BytesIO(content))
    return re.sub(r'\s+', ' ', ' '.join(page.extract_text() or '' for page in reader.pages))


def pdf_fields(content):
    """{field name: value} of the form fields."""
    return {name: field.get('/V') for name, field in (PdfReader(io.BytesIO(content)).get_fields() or {}).items()}
