"""Every organisation has its own contract text, edited on the site. New contracts start with a copy of it."""
import json
from io import BytesIO

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse
from docx import Document

from contracts.models import ActivityLog, ContractNew, ContractTemplate
from contracts.sections import contract_sections, standard_sections, template_of
from contracts.tests import Fixtures, editor_text
from users.models import Department, UserProfile


@override_settings(NOTIFICATIONS_BACKGROUND=False)
class TemplateTests(Fixtures, TestCase):
    def setUp(self):
        super().setUp()
        self.other = Department.objects.create(department_name='Ikkinchi', tin_number='2', category='1')
        ActivityLog.objects.all().delete()

    def page(self, department=None, **query):
        return self.client.get(self.url(department), query)

    def url(self, department=None, name='template'):
        return reverse(f'contracts:{name}', args=[(department or self.department).pk])

    def save(self, sections, department=None, page=None, name='template'):
        page = page or self.page(department)
        return self.client.post(self.url(department, name), {
            'version': page.context['version'], 'sections': json.dumps(sections)})

    def change(self, text, department=None):
        """The template with another text in its first point."""
        sections = editor_text(self.page(department))
        sections[0]['clauses'][0]['text'] = text
        self.assertRedirects(
            self.save(sections, department), reverse('users:edit_department', args=[(department or self.department).pk]))

    def first_point(self, contract):
        return contract_sections(ContractNew.objects.get(pk=contract.pk))[0]['clauses'][0]['text']

    def test_new_contracts_start_with_the_template_of_their_organisation(self):
        first = self.create()
        self.assertEqual(first.sections, standard_sections())
        self.change('Bizning shart')
        contract = self.create()
        for name in ('detail', 'context'):
            self.assertContains(self.client.get(reverse(f'contracts:{name}', args=[contract.pk])), 'Bizning shart')
        word = self.client.get(reverse('contracts:docx', args=[contract.public_token]))
        self.assertIn('2.1. Bizning shart', [paragraph.text for paragraph in Document(BytesIO(word.content)).paragraphs])
        self.assertEqual(self.client.get(reverse('contracts:pdf', args=[contract.public_token])).status_code, 200)

        self.assertEqual(template_of(self.other).sections, standard_sections())
        UserProfile.objects.filter(user=self.user).update(department=self.other)
        self.assertEqual(self.create().sections, standard_sections())

    def test_contracts_made_before_keep_their_text(self):
        stored, older = self.create(), self.create()
        ContractNew.objects.filter(pk=older.pk).update(sections=None)  # from before the templates
        texts = [self.first_point(contract) for contract in (stored, older)]
        files = [self.client.get(reverse('contracts:docx', args=[c.public_token])).content for c in (stored, older)]
        self.change('Yangi shart')
        self.assertEqual([self.first_point(contract) for contract in (stored, older)], texts)
        lines = [[p.text for p in Document(BytesIO(file)).paragraphs] for file in files]
        now = [[p.text for p in Document(BytesIO(self.client.get(
            reverse('contracts:docx', args=[c.public_token])).content)).paragraphs] for c in (stored, older)]
        self.assertEqual(now, lines)

    def test_a_contract_can_go_back_to_the_template(self):
        self.change('Shablon <b>matni</b>')
        contract = self.create()
        page = self.client.get(reverse('contracts:context', args=[contract.pk]))
        self.assertEqual(page.context['standard']['clauses']['2.1'], 'Shablon <b>matni</b>')
        self.assertContains(page, self.url())  # the way to the template
        # the template page itself goes back to the text of the site
        self.assertNotEqual(self.page().context['standard']['clauses']['2.1'], 'Shablon <b>matni</b>')

    def test_points_are_found_again_after_the_template_changed(self):
        sections = editor_text(self.page())
        sections[0]['clauses'].append({'text': 'Yangi band', 'std': None})
        sections.append({'header': 'YANGI', 'std': None, 'clauses': [{'text': 'Oxirgi', 'std': 'x'}]})
        self.save(sections)
        contract = self.create()
        keys = [clause['std'] for section in contract.sections for clause in section['clauses']]
        self.assertEqual(len(set(keys)), len(keys))
        self.assertNotIn(None, keys + [section['std'] for section in contract.sections])
        key = contract.sections[0]['clauses'][-1]['std']

        sections = editor_text(self.page())  # move the point up and reword it
        sections[0]['clauses'].insert(0, {**sections[0]['clauses'].pop(), 'text': 'Boshqacha band'})
        self.save(sections)
        page = self.client.get(reverse('contracts:context', args=[contract.pk]))
        self.assertEqual(page.context['standard']['clauses'][key], 'Boshqacha band')
        self.assertEqual(page.context['sections'][0]['clauses'][-1]['text'], 'Yangi band')

        # a point that the template lost stays in the contract, and saving without a change stores nothing new
        sections[0]['clauses'].pop(0)
        self.save(sections)
        ActivityLog.objects.all().delete()
        self.save_text(contract, page, editor_text(page))
        before = contract.sections
        contract.refresh_from_db()
        self.assertEqual(contract.sections, before)
        self.assertFalse(ActivityLog.objects.exists())

    def test_saving_without_a_change_stores_nothing(self):
        self.save(editor_text(self.page()))
        self.assertFalse(ContractTemplate.objects.exists())
        self.assertFalse(ActivityLog.objects.exists())

    def test_wrong_text_is_refused(self):
        for wrong in ('', '[]', '[{"header": "A", "clauses": []}]', '[{"header": "A", "std": [], "clauses": [{"text": "", "std": {}}]}]'):
            data = {'version': self.page().context['version'], 'sections': wrong}
            self.assertContains(self.client.post(self.url(), data), 'alert-danger')
            self.assertEqual(self.client.post(self.url(name='preview_template'), data).status_code, 400)
        self.assertFalse(ContractTemplate.objects.exists())

    def test_two_people_at_once(self):
        page = self.page()
        mine = editor_text(page)
        self.change('Ularniki')
        mine[0]['clauses'][1]['text'] = 'Meniki'
        answer = self.save(mine, page=page)
        self.assertContains(answer, 'boshqa xodim')
        self.assertContains(answer, '>Meniki</div>')
        self.assertEqual(template_of(self.department).sections[0]['clauses'][0]['text'], 'Ularniki')
        self.save(mine, page=answer)
        self.assertEqual(template_of(self.department).sections[0]['clauses'][1]['text'], 'Meniki')

    def test_preview_needs_no_contract_and_saves_nothing(self):
        sections = editor_text(self.page())
        sections[0]['clauses'][0]['text'] = 'Sinov <script>alert(1)</script><b>matni</b>'
        preview = self.save(sections, name='preview_template')
        self.assertContains(preview, '2.1. Sinov <b>matni</b>')
        self.assertContains(preview, 'ROADSTAR')
        self.assertNotContains(preview, 'alert(1)')
        self.assertFalse(ContractTemplate.objects.exists() or ContractNew.objects.exists())

    def test_copy_from_another_organisation(self):
        self.assertFalse(self.page(self.other).context['others'])  # nobody has a template of their own yet
        self.change('Birinchi tashkilot sharti')
        page = self.page(self.other, **{'from': self.department.pk})
        self.assertTrue(page.context['unsaved'])
        self.assertContains(page, 'Birinchi tashkilot sharti')
        self.assertEqual(template_of(self.other).sections, standard_sections())  # not before "Saqlash"
        self.save(editor_text(page), self.other, page)
        texts = lambda department: [c['text'] for s in template_of(department).sections for c in s['clauses']]
        self.assertEqual(texts(self.other), texts(self.department))
        self.assertEqual(self.page(self.other, **{'from': '999'}).status_code, 404)
        self.assertEqual(self.page(self.other, **{'from': 'x'}).status_code, 200)

    def test_only_for_the_people_of_the_organisation(self):
        self.change('Birinchi tashkilot sharti')
        clerk = User.objects.create_user('kassir')
        UserProfile.objects.create(user=clerk, role='moder', department=self.other).departments.add(self.other)
        self.client.force_login(clerk)
        self.assertEqual(self.page().status_code, 404)
        self.assertEqual(self.client.post(self.url(), {}).status_code, 404)
        self.assertEqual(self.client.post(self.url(name='preview_template'), {}).status_code, 404)
        self.assertEqual(self.page(self.other, **{'from': self.department.pk}).status_code, 404)
        self.assertFalse(self.page(self.other).context['others'])
        self.change('Ikkinchi tashkilot sharti', self.other)
        self.client.logout()
        self.assertEqual(self.page().status_code, 302)

    def test_the_log_tells_who_changed_the_template(self):
        self.change('Yangi shart')
        entry = ActivityLog.objects.get()
        self.assertEqual((entry.event, entry.label, entry.author, entry.department),
                         ('edit', '"ROADSTAR" MCHJ', self.user, self.department))
        self.assertEqual([(field, new) for field, _old, new in entry.changes], [('point 2.1', 'Yangi shart')])
        UserProfile.objects.filter(user=self.user).update(role='superadmin')
        page = self.client.get(reverse('users:activity'), {'kind': 'template'})
        self.assertContains(page, 'Yangi shart')
        self.assertContains(page, f'href="{self.url()}"')

    def test_ways_to_the_template(self):
        for name, args in (('users:departments', []), ('users:edit_department', [self.department.pk])):
            self.assertContains(self.client.get(reverse(name, args=args)), self.url())
        self.assertNotContains(self.client.get(reverse('users:create_department')), 'contracts/template/')

    def test_lists_do_not_load_the_long_texts(self):
        self.create()
        page = self.client.get(reverse('contracts:index'))
        self.assertEqual(page.context['page'].object_list[0].get_deferred_fields(), {'sections', 'columns', 'parties'})
