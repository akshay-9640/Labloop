import importlib.util
import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError

spec = importlib.util.spec_from_file_location("labloop_baseten_access", Path(__file__).resolve().parents[1] / "scripts/check_baseten_access.py")
access = importlib.util.module_from_spec(spec)
spec.loader.exec_module(access)


class BasetenAccessTests(unittest.TestCase):
    def invoke(self, opener, secret="fake-test-key", tty=True):
        output = io.StringIO()
        with patch.object(access.sys.stdin, "isatty", return_value=tty), \
                patch.object(access.getpass, "getpass", return_value=secret), \
                patch.object(access, "build_opener", return_value=opener), \
                redirect_stdout(output), redirect_stderr(output):
            result = access.main()
        return result, output.getvalue()

    def test_only_get_model_list_and_fixed_exact_slug_check(self):
        response = Mock(status=200)
        response.read.return_value = ('{"data":[{"id":"' + access.MODEL + '"}]}').encode()
        opener = Mock()
        opener.open.return_value.__enter__ = Mock(return_value=response)
        opener.open.return_value.__exit__ = Mock(return_value=False)
        code, text = self.invoke(opener)
        self.assertEqual(code, 0)
        self.assertIn("exact hackathon model is listed", text)
        request = opener.open.call_args.args[0]
        self.assertEqual(request.get_method(), "GET")
        self.assertEqual(request.full_url, "https://inference.baseten.co/v1/models")
        self.assertIsNone(request.data)
        self.assertEqual(request.get_header("Authorization"), "Bearer fake-test-key")
        self.assertNotIn("fake-test-key", text)
        self.assertEqual(opener.open.call_count, 1)

    def test_403_does_not_print_raw_body_or_retry_or_claim_inference_denied(self):
        opener = Mock()
        opener.open.side_effect = HTTPError(access.MODELS_ENDPOINT, 403, "Forbidden", {},
                                            io.BytesIO(b'{"message":"invalid api key fake-test-key"}'))
        code, text = self.invoke(opener)
        self.assertEqual(code, 2)
        self.assertIn("HTTP status: 403", text)
        self.assertIn("invalid credential", text)
        self.assertIn("cannot establish inference access", text)
        self.assertNotIn("fake-test-key", text)
        self.assertNotIn('{"message"', text)
        self.assertEqual(opener.open.call_count, 1)

    def test_links_headers_quotes_blank_and_noninteractive_input_do_not_send(self):
        for key in ("", "https://example.com/secret", "Bearer fake-test-key", '"fake-test-key"'):
            opener = Mock()
            self.assertEqual(self.invoke(opener, secret=key)[0], 2)
            opener.open.assert_not_called()
        opener = Mock()
        self.assertEqual(self.invoke(opener, tty=False)[0], 2)
        opener.open.assert_not_called()

    def test_fixed_error_categories_do_not_echo_arbitrary_text(self):
        self.assertIn("gateway/filter", access.error_category(b'<html>Cloudflare fake-test-key</html>'))
        self.assertIn("access restriction", access.error_category(b'not authorized for this model fake-test-key'))
        self.assertNotIn("fake-test-key", access.error_category(b'arbitrary fake-test-key response'))
