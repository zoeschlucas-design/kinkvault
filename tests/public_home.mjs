// Run after python cloudflare_build.py --prepare-mongo-only
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const read = path => readFileSync('.cloud-native/' + path, 'utf8');
const worker = read('worker.mjs');
const start = worker.indexOf('const r=await env.ASSETS.fetch(req)');
assert.ok(start > 0);
const policy = new Function('req','env','publicHost','sec',`
  const u=new URL(req.url), path=u.pathname;
  return (async()=>{${worker.slice(start,worker.indexOf('},async scheduled',start))}})();
`);
const origin = 'https://kinkvault.online';
async function check(path, pub=true, headers={}, status=200) {
  const env={ASSETS:{fetch:async()=>new Response('',{headers:{'Content-Type':'text/html',...headers},status})}};
  return (await policy(new Request(origin+path),env,pub,{'X-Robots-Tag':'noindex, nofollow','Cache-Control':'private, no-store'})).headers;
}
const home=await check('/');
assert.equal(home.get('X-Robots-Tag'),'index, follow');
assert.equal(home.get('Cloudflare-CDN-Cache-Control'),'no-store');
for(const args of [['/admin'],['/login'],['/?token=test'],['/',false],['/',true,{'Set-Cookie':'test=1'}],['/',true,{},404]]) {
  assert.equal((await check(...args)).get('X-Robots-Tag'),'noindex, nofollow');
}
assert.equal((await check('/sitemap.xml',true,{'Content-Type':'application/xml'})).has('X-Robots-Tag'),false);
const html=read('frontend/public/index.html');
assert.equal(JSON.parse(html.match(/application\/ld\+json">([^<]+)/)[1]).isFamilyFriendly,false);
assert.ok(read('frontend/public/robots.txt').includes(origin+'/sitemap.xml'));
assert.ok(read('frontend/public/sitemap.xml').includes('<loc>'+origin+'/</loc>'));
assert.match(read('frontend/src/App.js'),/const Admin = lazyPage/);
