import base64, os, subprocess, sys, tempfile, unittest

class HostedTests(unittest.TestCase):
    def test_hosted_auth_and_limits(self):
        with tempfile.TemporaryDirectory() as d:
            code = '''
import base64, os
import hosted
c = hosted.app.test_client()
base = 'https://clipshelf.example'
assert c.get('/', base_url=base).status_code == 401
assert c.get('/api/status', base_url=base).status_code == 401
assert c.get('/static/app.js', base_url=base).status_code == 401
assert c.get('/api/jobs', base_url=base).status_code == 401
assert c.get('/api/jobs/abc/file', base_url=base).status_code == 401
h = {'Authorization':'Basic '+base64.b64encode(b'clipshelf:testing-secure-long-password').decode()}
assert c.get('/',base_url=base,headers=h).status_code == 200
assert b'CLOUD' in c.get('/',base_url=base,headers=h).data
status = c.get('/api/status',base_url=base,headers=h)
assert status.status_code == 200
assert c.post('/api/jobs',base_url=base,headers=h,json={}).status_code == 403
h['X-ClipShelf-Token']=status.json['token']
assert c.post('/api/jobs',base_url=base,headers=h,json={'url':'https://youtu.be/a','quality':'2160'}).status_code == 400
assert c.post('/api/jobs',base_url=base,headers=h,json={'url':'https://youtu.be/a','clip':True,'start':0,'end':301}).status_code == 400
assert c.post('/api/jobs',base_url=base,headers=h,json={'url':'http://127.0.0.1/private'}).status_code == 400
'''
            env={**os.environ,'CLIPSHELF_HOSTED_PASSWORD':'testing-secure-long-password','CLIPSHELF_DATA':d+'/data','CLIPSHELF_DOWNLOADS':d+'/downloads'}
            subprocess.run([sys.executable,'-c',code],env=env,check=True)
    def test_missing_password_fails_closed(self):
        env={**os.environ}; env.pop('CLIPSHELF_HOSTED_PASSWORD',None)
        result=subprocess.run([sys.executable,'-c','import hosted'],env=env,capture_output=True)
        self.assertNotEqual(result.returncode,0)

if __name__ == '__main__': unittest.main()
