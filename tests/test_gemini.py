import json
import os
import unittest
from unittest.mock import patch
from agent.models import GeminiModel, GeminiAPIError, gemini_functions
from agent.harness import safe
from guardrails.budget import Budget, BudgetExceeded
from schemas.runtime import Settings


class GeminiTests(unittest.TestCase):
    def test_rest_tool_call_auth_schema_and_usage_contract(self):
        payload = {'usageMetadata': {'totalTokenCount': 182}, 'candidates': [{'content': {'parts': [{'functionCall': {'name': 'get_contest_detail', 'args': {'contest_id': 'known-id'}}}]}}]}
        with patch.dict(os.environ, {'GEMINI_API_KEY': 'test-key-only'}), patch('agent.models.requests.post') as post:
            post.return_value.status_code = 200
            post.return_value.json.return_value = payload
            budget = Budget(Settings())
            result = GeminiModel('gemini-test').decide({'request': 'AI 공모전'}, budget)
            self.assertEqual(result.name, 'get_contest_detail')
            self.assertEqual(result.arguments, {'contest_id': 'known-id'})
            self.assertEqual(budget.tokens, 182)
            self.assertEqual(post.call_args.kwargs['headers']['x-goog-api-key'], 'test-key-only')
            self.assertNotIn('test-key-only', post.call_args.args[0])
            body = post.call_args.kwargs['json']
            self.assertEqual(body['toolConfig']['functionCallingConfig']['mode'], 'ANY')
            self.assertNotIn('$ref', json.dumps(body['tools']))
            self.assertIn('parametersJsonSchema', body['tools'][0]['functionDeclarations'][0])

    def test_token_reservation_prevents_request(self):
        with patch.dict(os.environ, {'GEMINI_API_KEY': 'test-only'}), patch('agent.models.requests.post') as post:
            with self.assertRaises(BudgetExceeded):
                GeminiModel().decide({}, Budget(Settings(max_tokens=20)))
            post.assert_not_called()

    def test_missing_key_and_malformed_response_not_success(self):
        with patch.dict(os.environ, {'GEMINI_API_KEY': '', 'GOOGLE_API_KEY': ''}), patch('agent.models.requests.post') as post:
            with self.assertRaisesRegex(ValueError, 'missing_gemini'):
                GeminiModel().decide({}, Budget(Settings()))
            post.assert_not_called()
        with patch.dict(os.environ, {'GEMINI_API_KEY': 'test-only'}), patch('agent.models.requests.post') as post:
            post.return_value.status_code = 200
            post.return_value.json.return_value = {'candidates': [], 'usageMetadata': {'totalTokenCount': 7}}
            budget = Budget(Settings())
            with self.assertRaisesRegex(ValueError, 'expected_one'):
                GeminiModel().decide({}, budget)
            self.assertEqual(budget.tokens, 7)

    def test_gemini_keys_are_redacted(self):
        token = 'AIza-test-only-synthetic-long-key-123456789'
        with patch.dict(os.environ, {'GEMINI_API_KEY': token}):
            self.assertNotIn(token, json.dumps(safe({'message': token, 'api_key': token})))

    def test_model_name_cannot_change_api_host_or_path(self):
        with self.assertRaises(ValueError):
            GeminiModel('../secrets?key=x')

    def test_applied_profile_cannot_be_called_again(self):
        self.assertIn('set_conditions', [f['name'] for f in gemini_functions(False)])
        self.assertNotIn('set_conditions', [f['name'] for f in gemini_functions(True)])
        payload = {'usageMetadata': {'totalTokenCount': 11}, 'candidates': [{'content': {'parts': [{'functionCall': {'name': 'search_contests', 'args': {'sites': ['linkareer']}}}]}}]}
        with patch.dict(os.environ, {'GEMINI_API_KEY': 'test-only'}), patch('agent.models.requests.post') as post:
            post.return_value.status_code = 200
            post.return_value.json.return_value = payload
            GeminiModel().decide({'conditions_set': True}, Budget(Settings()))
            names = [d['name'] for d in post.call_args.kwargs['json']['tools'][0]['functionDeclarations']]
            self.assertNotIn('set_conditions', names)
            self.assertNotIn('candidateCount', post.call_args.kwargs['json']['generationConfig'])

    def test_errors_distinguish_key_quota_model_and_execution(self):
        from desktop_app.core import failure_message
        from unittest.mock import Mock
        for status, code in [(401, 'invalid_api_key'), (403, 'permission_denied'), (404, 'model_unavailable'), (429, 'rate_limit'), (400, 'invalid_request')]:
            response = Mock(status_code=status)
            response.json.return_value = {'error': {'message': 'provider reply with secret key'}}
            error = GeminiAPIError.from_response(response)
            self.assertEqual(error.code, code)
            self.assertNotIn('secret key', error.user_message)
        self.assertIn('키 인증 실패가 아닙니다', failure_message({'finish_reason': 'duplicate_tool_call'}))

    def test_transient_provider_failure_retries_once(self):
        from unittest.mock import Mock
        transient = Mock(status_code=503)
        success = Mock(status_code=200)
        success.json.return_value = {'usageMetadata': {'totalTokenCount': 9}, 'candidates': [{'content': {'parts': [{'functionCall': {'name': 'finish', 'args': {}}}]}}]}
        with patch.dict(os.environ, {'GEMINI_API_KEY': 'test-only'}), patch('agent.models.requests.post', side_effect=[transient, success]) as post, patch('agent.models.time.sleep'):
            result = GeminiModel().decide({'conditions_set': True}, Budget(Settings()))
            self.assertEqual(result.name, 'finish')
            self.assertEqual(post.call_count, 2)
