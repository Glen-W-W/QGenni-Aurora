import io, json, os, unittest
from unittest.mock import patch
from urllib.error import HTTPError
import groq_backend as g

class Tests(unittest.TestCase):
    def call(self):
        return g.complete([{'role':'user','content':'Hola'}], budget=64, temperature=.7)
    def setUp(self):
        env = patch.dict(os.environ, {'GROQ_API_KEY':'gsk_fake123'})
        env.start(); self.addCleanup(env.stop)
    def test_request(self):
        response = {'choices':[{'message':{'content':'¡Hola!'},'finish_reason':'stop'}]}
        with patch.object(g,'_open', return_value=io.BytesIO(json.dumps(response).encode())) as m:
            self.assertEqual(self.call()['message']['content'],'¡Hola!')
            req = m.call_args.args[0]
            self.assertEqual(req.get_header('User-agent'),'QGenni/2.0.1')
            self.assertEqual(req.get_header('Authorization'),'Bearer gsk_fake123')
            self.assertEqual(req.full_url,g.URL)
    def check_error(self, status, raw, expected):
        exc=HTTPError(g.URL,status,'error',{},io.BytesIO(raw))
        with patch.object(g,'_open',side_effect=exc) as m:
            with self.assertRaisesRegex(ValueError,expected) as raised:
                self.call()
            self.assertNotIn('gsk_fake123',str(raised.exception))
            m.assert_called_once()
    def test_cloudflare(self): self.check_error(403,b'error code: 1010','403/1010')
    def test_permission(self): self.check_error(403,b'{"error":{"code":"model_permission_denied"}}','permiso del modelo')
    def test_generic(self): self.check_error(403,b'<html>gsk_fake123</html>','causa no identificada')
    def test_invalid_key(self): self.check_error(401,b'{}','401')
    def test_quota(self): self.check_error(429,b'{}','429')
    def test_no_redirect(self):
        self.assertIsNone(g.NoRedirect().redirect_request(None,None,302,'',{},'https://example.com'))

if __name__ == '__main__': unittest.main()
