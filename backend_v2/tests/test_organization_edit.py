import csv
from dataclasses import replace
import io
from pathlib import Path
import tempfile
import unittest
import time
import sqlite3
from unittest.mock import patch

from fastapi.testclient import TestClient
from backend_v2.analytics import user_usage
from backend_v2.app import create_app
from backend_v2.cache import Cache
from backend_v2.organization import load_org
from backend_v2.organization_edit import assign, mapping_options, MappingConflict
from backend_v2.settings import Settings
from backend_v2.sync import Synchronizer
from backend_v2.tests.test_backend import FakeClient


class OrganizationEditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / 'users.csv'
        self.path.write_text('이름,실,팀,직급,비고\n동명,본부A,가팀,팀장,"메모, 보존"\n동명,본부B,나팀,연구원,다른 메모\nCSV전용,본부C,다팀,팀장,제외\n', encoding='utf-8-sig')
        self.settings = Settings(base_url='http://example.invalid', api_token='synthetic',
                                 cache_path=self.root/'cache.sqlite3', org_csv=self.path,
                                 dashboard_token='test-only')
        self.cache = Cache(self.settings.cache_path)
        upstream = FakeClient()
        upstream.people[0]['name'] = upstream.people[1]['name'] = '동명'
        Synchronizer(self.settings, self.cache, upstream).run('full')
        self.http = TestClient(create_app(self.settings, self.cache))
        self.addCleanup(self.http.close)
        self.headers = {'Authorization': 'Bearer test-only'}

    def options(self):
        response = self.http.get('/api/dashboard/v2/organization/mapping', params={'userId':'u1'},headers=self.headers)
        self.assertEqual(response.status_code,200,response.text)
        return response.json()

    def save(self, row='0', user='u1', revision=None):
        return self.http.post('/api/dashboard/v2/organization/mapping',headers=self.headers,
            json={'userId':user,'rowKey':row,'revision':revision or self.options()['revision']})

    def test_duplicate_names_can_be_assigned_and_reassigned_without_resync(self):
        before = user_usage(self.cache,self.settings,range_value='all')
        self.assertTrue(all(p['mapping']=='동명이인 확인 필요' for p in before['detail']['records'] if p['name']=='동명'))
        original = self.path.read_bytes()
        self.assertEqual(self.options()['user']['email'],'u1@example.invalid')
        self.assertEqual(self.save().status_code,200)
        self.assertEqual(self.save('1','u2').status_code,200)
        after = user_usage(self.cache,self.settings,range_value='all')
        records = {p['id']:p for p in after['detail']['records']}
        self.assertEqual(records['u1']['team'],'가팀')
        self.assertEqual(records['u2']['team'],'나팀')
        self.assertEqual(records['u2']['questions'],0)
        self.assertEqual(len(records),3)  # CSV-only entry never adds a user.
        self.assertEqual(records['u1']['questions'],before['summary']['questions'])
        backups = list(self.root.glob('users.csv.backup-*.bak'))
        self.assertTrue(any(p.read_bytes()==original for p in backups))
        self.assertIn('메모, 보존',self.path.read_text(encoding='utf-8-sig'))
        # A new, unbound row can replace an account's previous explicit assignment.
        self.assertEqual(self.save('2').status_code,200)
        org,_ = load_org(self.path)
        self.assertEqual([r['id'] for r in org],['','u2','u1'])

    def test_other_account_conflict_stale_csv_and_unknown_user_do_not_write(self):
        first=self.options()
        self.assertEqual(self.save().status_code,200)
        original=self.path.read_bytes()
        self.assertEqual(self.save('0','u2').status_code,409)
        self.assertEqual(self.save('1',revision=first['revision']).status_code,409)
        self.assertEqual(self.save('1','not-in-roster').status_code,404)
        self.assertEqual(self.save('999').status_code,422)
        self.assertEqual(self.path.read_bytes(),original)

    def test_auth_required_and_no_csv_configuration(self):
        url='/api/dashboard/v2/organization/mapping'
        self.assertEqual(self.http.get(url,params={'userId':'u1'}).status_code,401)
        self.assertEqual(self.http.post(url,json={}).status_code,401)
        with TestClient(create_app(replace(self.settings,org_csv=None),self.cache)) as http:
            self.assertEqual(http.get(url,params={'userId':'u1'},headers=self.headers).status_code,422)

    def test_cp949_aliases_unknown_columns_and_newlines_are_preserved(self):
        original='성명,본부,팀,직급,user_id,기타\r\n동명,본부A,가팀,팀장,,"줄1\n줄2"\r\n'
        self.path.write_bytes(original.encode('cp949'))
        opts=mapping_options(self.path)
        assign(self.path,'u1','0',opts['revision'])
        result=self.path.read_bytes().decode('cp949')
        rows=list(csv.DictReader(io.StringIO(result)))
        self.assertEqual(rows[0]['user_id'],'u1')
        self.assertEqual(rows[0]['기타'],'줄1\n줄2')
        self.assertNotIn('사용자 ID',result)

    def test_atomic_replace_failure_keeps_original_and_cleans_lock(self):
        original=self.path.read_bytes()
        with patch('backend_v2.organization_edit.os.replace',side_effect=PermissionError):
            self.assertEqual(self.save().status_code,422)
        self.assertEqual(self.path.read_bytes(),original)
        self.assertFalse(list(self.root.glob('*.tmp')))
        self.assertFalse(list(self.root.glob('*.lock')))
        self.assertEqual(self.save().status_code,200)

    def test_concurrent_save_lock_is_respected(self):
        lock=self.path.with_name(self.path.name+'.mapping.lock')
        lock.touch()
        original=self.path.read_bytes()
        with self.assertRaises(MappingConflict):
            assign(self.path,'u1','0',mapping_options(self.path)['revision'])
        self.assertEqual(self.path.read_bytes(),original)
        self.assertTrue(lock.exists())

    def test_queue_shows_duplicate_accounts_even_after_mapping_and_zero_usage(self):
        url='/api/dashboard/v2/organization/users'
        with patch.object(self.cache,'status',side_effect=AssertionError('Do not scan message counts')):
            self.assertEqual(self.options()['user']['id'],'u1')
            response=self.http.get(url,headers=self.headers)
        self.assertEqual(response.status_code,200,response.text)
        before=response.json()
        self.assertEqual(before['duplicateUsers'],2)
        self.assertEqual(before['unmappedUsers'],3)
        self.assertEqual({u['id'] for u in before['users']},{'u1','u2','u3'})
        self.assertEqual(self.save().status_code,200)
        after=self.http.get(url,headers=self.headers).json()
        self.assertEqual(after['duplicateUsers'],2)
        self.assertEqual(after['unmappedUsers'],2)
        linked=next(u for u in after['users'] if u['id']=='u1')
        self.assertTrue(linked['duplicateName'])
        self.assertEqual(linked['mapping'],'매핑 완료')
        self.assertEqual(linked['team'],'가팀')
        self.assertEqual(self.http.get(url).status_code,401)

    def test_csv_duplicate_name_is_in_queue_even_with_one_api_account(self):
        self.path.write_text('이름,실,팀,직급\nSynthetic 3,A,가팀,팀장\nSynthetic 3,B,나팀,팀장\n')
        payload=self.http.get('/api/dashboard/v2/organization/users',headers=self.headers).json()
        user=next(u for u in payload['users'] if u['id']=='u3')
        self.assertTrue(user['duplicateName'])
        self.assertEqual(user['mapping'],'동명이인 확인 필요')

    def test_stalled_csv_read_returns_gateway_timeout(self):
        from backend_v2.organization_edit import mapping_options as real_options
        def slow_options(path):
            time.sleep(.06)
            return real_options(path)
        with patch('backend_v2.organization_api.READ_TIMEOUT_SECONDS',.01), patch('backend_v2.organization_api.mapping_options',side_effect=slow_options):
            response=self.http.get('/api/dashboard/v2/organization/mapping',params={'userId':'u1'},headers=self.headers)
        self.assertEqual(response.status_code,504,response.text)
        self.assertIn('CSV',response.json()['detail'])

    def test_db_lock_reports_service_unavailable(self):
        with patch.object(self.cache,'connect',side_effect=sqlite3.OperationalError('locked')):
            response=self.http.get('/api/dashboard/v2/organization/users',headers=self.headers)
        self.assertEqual(response.status_code,503,response.text)
        self.assertIn('DB',response.json()['detail'])


if __name__=='__main__':
    unittest.main()
