import importlib
import json
from types import SimpleNamespace
from unittest.mock import patch

from django.apps import apps
from django.db import connection
from django.test import RequestFactory, TestCase

from main.views import _role_meta

from . import views
from .diamond_prices import PRICE_DEFINITIONS_BY_KEY
from .models import ChatRoleOrder

migration = importlib.import_module('bot.migrations.0005_fitnachi_role_order')


class RoleOrderMigrationTests(TestCase):
    def test_upgrades_old_30_and_60_defaults_once(self):
        for count in (30, 60):
            for fifth in ('KOLDUN', 'FUQARO'):
                roles = list(migration.LEGACY_ORDER[:count])
                roles[4] = fifth
                row = ChatRoleOrder.objects.create(chat_id=ChatRoleOrder.objects.count() + 1, roles=roles)
                migration.add_fitnachi_to_legacy_defaults(apps, SimpleNamespace(connection=connection))
                row.refresh_from_db()
                expected = list(roles)
                expected[18] = 'FITNACHI'
                self.assertEqual(row.roles, expected)
                timestamp = row.updated_at
                migration.add_fitnachi_to_legacy_defaults(apps, SimpleNamespace(connection=connection))
                row.refresh_from_db()
                self.assertEqual(row.updated_at, timestamp)

    def test_preserves_custom_order_and_existing_fitnachi_position(self):
        custom = list(migration.LEGACY_ORDER)
        custom[3], custom[5] = custom[5], custom[3]
        updated = list(views.DEFAULT_ROLE_ORDER)
        updated[4], updated[18] = updated[18], updated[4]
        for i, roles in enumerate((custom, updated), 1):
            row = ChatRoleOrder.objects.create(chat_id=i, roles=roles)
            migration.add_fitnachi_to_legacy_defaults(apps, SimpleNamespace(connection=connection))
            row.refresh_from_db()
            self.assertEqual(row.roles, roles)


class RoleOrderViewTests(TestCase):
    def request(self, roles=None):
        factory = RequestFactory()
        request = factory.get('/group/roles/') if roles is None else factory.post(
            '/group/roles/', json.dumps({'roles': roles}), content_type='application/json')
        request.session = {'tg_authenticated': True, 'tg_chat_id': -1001}
        return request

    def render_view(self, request):
        with patch.object(views.Chat.objects, 'filter') as query:
            query.return_value.first.return_value = SimpleNamespace(title='Test group')
            return views.group_role_order(request)

    def test_opening_editor_preserves_saved_order_without_selects(self):
        roles = list(views.DEFAULT_ROLE_ORDER)
        roles[4], roles[18] = roles[18], roles[4]
        row = ChatRoleOrder.objects.create(chat_id=-1001, roles=roles)
        timestamp = row.updated_at
        response = self.render_view(self.request())
        html = response.content.decode().split('<script')[0]
        self.assertEqual(html.count('class="role-label"'), 60)
        self.assertNotIn('<select', html)
        self.assertContains(response, '<span class="role-label">😈 Fitnachi</span>', count=1)
        row.refresh_from_db()
        self.assertEqual(row.roles, roles)
        self.assertEqual(row.updated_at, timestamp)

    def test_first_visit_displays_default_with_fitnachi_without_writing(self):
        response = self.render_view(self.request())
        self.assertContains(response, 'data-role="FITNACHI"', count=1)
        self.assertEqual(views.DEFAULT_ROLE_ORDER[18], 'FITNACHI')
        self.assertFalse(ChatRoleOrder.objects.exists())

    def test_existing_legacy_civilian_slot_displays_alikhanov_without_writing(self):
        roles = list(views.DEFAULT_ROLE_ORDER[:30])
        roles[14] = 'FUQARO'
        roles[4], roles[18] = roles[18], roles[4]
        row = ChatRoleOrder.objects.create(chat_id=-1001, roles=roles)

        response = self.render_view(self.request())

        self.assertContains(response, 'data-role="ALIKHANOV" data-team="tinch"', count=1)
        self.assertContains(response, '<span class="role-label">🎅🏻 Alikhanov</span>', count=1)
        updated = views._normalize_role_order(roles)
        self.assertEqual(updated[14], 'ALIKHANOV')
        self.assertEqual(updated[4], 'FITNACHI')
        row.refresh_from_db()
        self.assertEqual(row.roles, roles)

    def test_existing_alikhanov_in_custom_position_is_preserved(self):
        roles = list(views.DEFAULT_ROLE_ORDER)
        roles[14], roles[3] = roles[3], roles[14]

        response = self.render_view(self.request(roles))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(ChatRoleOrder.objects.get(chat_id=-1001).roles, roles)
        self.assertEqual(views._normalize_role_order(roles), roles)
        self.assertEqual(views._normalize_role_order(roles[:10]), roles)

    def test_opening_legacy_or_invalid_order_never_overwrites_storage(self):
        for roles in (list(migration.LEGACY_ORDER[:30]), ['UNKNOWN_ROLE'], []):
            with self.subTest(roles=roles):
                row, _ = ChatRoleOrder.objects.update_or_create(chat_id=-1001, defaults={'roles': roles})
                timestamp = row.updated_at
                response = self.render_view(self.request())
                self.assertEqual(response.status_code, 200)
                html = response.content.decode().split('<script')[0]
                self.assertEqual(html.count('class="role-label"'), 60)
                row.refresh_from_db()
                self.assertEqual(row.roles, roles)
                self.assertEqual(row.updated_at, timestamp)

    def test_saves_fitnachi_in_an_earlier_position(self):
        roles = list(views.DEFAULT_ROLE_ORDER)
        roles[4], roles[18] = roles[18], roles[4]
        response = self.render_view(self.request(roles))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(json.loads(response.content)['ok'])
        self.assertEqual(ChatRoleOrder.objects.get(chat_id=-1001).roles, roles)

    def test_duplicate_fitnachi_does_not_overwrite_saved_order(self):
        ChatRoleOrder.objects.create(chat_id=-1001, roles=list(views.DEFAULT_ROLE_ORDER))
        roles = list(views.DEFAULT_ROLE_ORDER)
        roles[4] = 'FITNACHI'
        response = self.render_view(self.request(roles))
        self.assertEqual(response.status_code, 422)
        self.assertIn('Fitnachi', json.loads(response.content)['errors'][0])
        self.assertEqual(ChatRoleOrder.objects.get(chat_id=-1001).roles, views.DEFAULT_ROLE_ORDER)

    def test_duplicate_alikhanov_does_not_overwrite_saved_order(self):
        ChatRoleOrder.objects.create(chat_id=-1001, roles=list(views.DEFAULT_ROLE_ORDER))
        roles = list(views.DEFAULT_ROLE_ORDER)
        roles[3] = 'ALIKHANOV'

        response = self.render_view(self.request(roles))

        self.assertEqual(response.status_code, 422)
        self.assertIn('Alikhanov', json.loads(response.content)['errors'][0])
        self.assertEqual(ChatRoleOrder.objects.get(chat_id=-1001).roles, views.DEFAULT_ROLE_ORDER)

    def test_alikhanov_defaults_match_the_shop_and_game_statistics(self):
        self.assertEqual(views.DEFAULT_ROLE_ORDER[14], 'ALIKHANOV')
        price = PRICE_DEFINITIONS_BY_KEY['active_role_alikhanov']
        self.assertEqual((price['label'], price['currency'], price['default']), ('🎅🏻 Alikhanov', 'diamond', 3))
        self.assertEqual(_role_meta('ALIKHANOV'), _role_meta('🎅🏻 Alikhanov'))
        self.assertEqual(_role_meta('🎅🏻 Alikhanov')['team'], 'city')
