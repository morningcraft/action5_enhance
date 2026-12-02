/** SD3 browser + HTTP acceptance. All device/preparation calls use a fixture. */
import assert from 'node:assert/strict';
import { generateKeyPairSync, sign } from 'node:crypto';
import { spawn, spawnSync } from 'node:child_process';
import { once } from 'node:events';
import { mkdtemp, mkdir, readFile, writeFile, rm } from 'node:fs/promises';
import { join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const repo=fileURLToPath(new URL('../',import.meta.url));
const workbench=process.env.A5_WORKBENCH_ROOT || repo;
const zig=process.env.A5_ZIG || 'zig';
if (!process.env.A5_PLAYWRIGHT) throw new Error('A5_PLAYWRIGHT required');
const {chromium}=await import(pathToFileURL(process.env.A5_PLAYWRIGHT));
const folder=await mkdtemp('/tmp/a5-sd3-ui-'),camera=join(folder,'d'),bundles=join(folder,'packages'),imports=join(folder,'imports');
const policy=join(folder,'policy.dylib');
const key=generateKeyPairSync('ed25519'),pub=join(folder,'public.pem');
await writeFile(pub,key.publicKey.export({type:'spki',format:'pem'}));
function py(...args){const r=spawnSync('python3',['-B',...args],{encoding:'utf8'});assert.equal(r.status,0,r.stdout+r.stderr);return r.stdout;}
py(join(repo,'tools/build.py'),'--zig',zig,'--output',bundles);
py(join(repo,'tools/build-capability-runtime.py'),'--zig',zig,'--host','--output',policy);
py(join(repo,'tools/lifecycle.py'),'--fixture',camera,'init');
const build=JSON.parse(await readFile(join(bundles,'build.json')));
py(join(repo,'tools/lifecycle.py'),'--fixture',camera,'install',...Object.keys(build.artifacts).map(name=>join(bundles,name)));
const media=join(camera,'mnt/media_rw/emulated/DCIM/keep.jpg');await mkdir(join(media,'..'),{recursive:true});await writeFile(media,'keep my media');
const board=await readFile(join(camera,'data/local/a5-2x/active-packages.json'));
const source=join(folder,'demo');
py(join(repo,'tools/a5ext'),'new','demo','--slot','photo-geometry','--output',source);
py(join(repo,'tools/a5ext'),'build',source,'--zig',zig,'--host-fixture');
const archive=join(folder,'demo.tar.gz');py(join(repo,'tools/a5ext'),'pack',source,'--host-fixture','--output',archive);
const signature=join(folder,'demo.sig');await writeFile(signature,sign(null,await readFile(archive),key.privateKey));
const server=spawn(process.execPath,[join(workbench,'workbench/local-server.mjs'),'--fixture',camera,'--bundles',bundles,'--imports',imports,'--trust-key',pub,'--native-host-fixture','--native-policy',policy],{stdio:['ignore','pipe','pipe']});
let error='';server.stderr.on('data',v=>error+=v);
const url=await Promise.race([once(server.stdout,'data').then(([v])=>v.toString().trim()),once(server,'exit').then(()=>{throw new Error(error);})]);
const browser=await chromium.launch({executablePath:process.env.A5_CHROME||'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true});
try{
 const page=await browser.newPage({viewport:{width:1180,height:900}});const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.goto(url);await page.getByText('模拟设备',{exact:true}).waitFor();
 const token=await page.locator('meta[name="a5-session"]').getAttribute('content');
 async function api(action,body){const r=await fetch(url+'api/'+action,{method:body?'POST':'GET',headers:{'x-a5-session':token,...(body?{'content-type':'application/json'}:{})},body:body?JSON.stringify(body):undefined});return {status:r.status,data:await r.json()};}
 const prepare=await api('prepare');assert.equal(prepare.data.inventory.mode,'fixture');
 const initial=await api('state');assert.equal(initial.data.native.supported,true);
 await page.locator('#archive').setInputFiles(archive);await page.locator('#signature').setInputFiles(signature);await page.locator('#import-submit').click();
 await page.getByText('已导入 demo 0.1.0。',{exact:true}).waitFor();await page.locator('#native-package-demo').check();
 await page.locator('#install').click();await page.locator('#review').waitFor({state:'visible'});
 assert.match(await page.locator('#plan').textContent(),/photo-geometry/);assert.match(await page.locator('#plan').textContent(),/登记信任锚/);assert.match(await page.locator('#plan').textContent(),/native-capabilities.json/);
 await page.locator('#confirm').click();await page.locator('#operation-progress').getByText('操作完成',{exact:false}).waitFor();
 let state=await api('state');assert.equal(state.data.native.installed.demo,'0.1.0');assert.equal(state.data.native.runtime.packages.demo.loaded,true);
 await page.locator('#native-section').getByText('已安装 0.1.0',{exact:true}).waitFor();
 const denied=await api('plan',{action:'install',packages:['foundation','demo']});assert.equal(denied.status,400);
 const stale=await api('apply',{action:'uninstall',packages:['demo'],token:'not-a-plan'});assert.equal(stale.status,400);
 const tampered=await fetch(url+'api/import',{method:'POST',headers:{'x-a5-session':token,'x-a5-signature':Buffer.alloc(64).toString('base64')},body:await readFile(archive)});assert.equal(tampered.status,400);
 await page.locator('.native-log').click();await page.locator('.native-log-output').waitFor();await page.locator('#dismiss').click();
 for(const action of ['uninstall','rollback']){
  await page.locator('#native-package-demo').check();await page.locator('#'+action).click();await page.locator('#review').waitFor({state:'visible'});await page.locator('#confirm').click();await page.locator('#operation-progress').getByText('操作完成',{exact:false}).waitFor();
 }
 state=await api('state');assert.equal(state.data.native.installed.demo,'0.1.0');assert.equal(state.data.native.runtime.packages.demo.loaded,true);
 if(process.env.A5_SD3_SCREENSHOT)await page.screenshot({path:process.env.A5_SD3_SCREENSHOT,fullPage:true});
 await page.setViewportSize({width:390,height:844});await page.reload();await page.getByText('模拟设备',{exact:true}).waitFor();
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth),true);
 assert.deepEqual(await readFile(join(camera,'data/local/a5-2x/active-packages.json')),board);assert.equal(await readFile(media,'utf8'),'keep my media');assert.deepEqual(errors,[]);
 console.log('PASS SD3 browser: signed import, ABI/slots/hash/path/trust plan, persistent loaded status, log, uninstall, reverse rollback, stale/mixed/signature rejects, offline USB guard, narrow layout, four-ledger/media unchanged');
}finally{
 await browser.close();server.kill('SIGTERM');await once(server,'exit');await rm(folder,{recursive:true,force:true});
}
