"""The interface in three languages. How to add or change a text: "Languages" in README.md."""
import re
from html.parser import HTMLParser
from pathlib import Path

from django.conf import settings
from django.template.loader import render_to_string
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import translation

from contracts.models import ContractNew, Notification
from contracts.tests import Fixtures
from contracts.utils import generate_contract_pdf
from users.models import Client_company, Client_Person, UserProfile
from users.views import User

# Latin words that are the same in Russian.
SAME = {
    'roadstar', 'uz', 'road', 'star', 'sms', 'pdf', 'word', 'excel', 'xls', 'xlsx', 'qr', 'email', 'e', 'mail',
    'gmail', 'com', 'didox', 'soliq', 'ctrl', 'esc', 'enter', 'aa', 'ism', 'o', 'zbekcha', 'english', 'eskiz',
}
TEXT_ATTRIBUTES = {
    'title', 'aria-label', 'placeholder', 'alt', 'data-label', 'data-error', 'data-download',
    'data-confirm', 'data-confirm-title', 'data-confirm-button',
}
VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'source', 'track', 'wbr'}


class PageTexts(HTMLParser):
    """Everything on a page that a person can read, except the parts marked lang="uz" (contract texts)."""

    def __init__(self, html):
        super().__init__()
        self.found, self.open = [], []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        hidden = tag in ('script', 'style') or (tag != 'html' and attrs.get('lang') == 'uz')
        inside = bool(self.open and self.open[-1][1])
        if tag not in VOID:
            self.open.append((tag, hidden or inside))
        if not hidden and not inside:
            self.found += [value for name, value in attrs.items() if name in TEXT_ATTRIBUTES and value]

    def handle_endtag(self, tag):
        while self.open and self.open.pop()[0] != tag:
            pass

    def handle_data(self, data):
        if data.strip() and not (self.open and self.open[-1][1]):
            self.found.append(' '.join(data.split()))
