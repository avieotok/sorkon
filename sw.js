// נפתח מיד מהמכשיר, גם בלי אינטרנט. גרסה חדשה יורדת ברקע, והדף מקבל הודעה.
const C='sorkon-1',F=['./','manifest.json','icon-192.png','icon-512.png','icon-180.png'];
self.addEventListener('install',e=>e.waitUntil(caches.open(C).then(c=>Promise.all(F.map(f=>fetch(f,{cache:'no-cache'}).then(r=>r.ok&&c.put(f,r))))).then(()=>self.skipWaiting())));
self.addEventListener('activate',e=>e.waitUntil(caches.keys().then(k=>Promise.all(k.filter(n=>n.startsWith('sorkon-')&&n!==C).map(n=>caches.delete(n)))).then(()=>self.clients.claim())));
self.addEventListener('fetch',e=>{
  const u=new URL(e.request.url);if(e.request.method!=='GET'||u.origin!==location.origin||u.searchParams.has('chk'))return;
  const page=e.request.mode==='navigate',key=page?new URL('./',self.registration.scope).href:u.origin+u.pathname;
  e.respondWith((async()=>{
    const c=await caches.open(C),hit=await c.match(key),old=hit&&page?hit.clone():null;
    const net=(async()=>{const r=await fetch(key,{cache:'no-cache'});if(!r.ok)return r;const k=r.clone();
      if(old){const[a,b]=await Promise.all([old.text(),r.clone().text()]);await c.put(key,k);if(a!==b)for(const w of await self.clients.matchAll({includeUncontrolled:true}))w.postMessage('new-version')}
      else await c.put(key,k);return r})();
    if(hit){e.waitUntil(net.catch(()=>{}));return hit}
    return net})());
});
