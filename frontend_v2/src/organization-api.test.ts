import {test} from 'node:test';
import assert from 'node:assert/strict';
import {loadMapping,loadMappingQueue,mappingRequest,mappingUsers,type MappingUser} from './organization-api';

test('mapping requests escape user ID and carry auth cookies without snapshot fallback',async()=>{
  const previous=globalThis.fetch;
  globalThis.fetch=async(url,options)=>{
    assert.equal(url,'/api/dashboard/v2/organization/mapping?userId=a%2Fb%3Fx');
    assert.equal(options?.credentials,'same-origin');
    assert.ok(options?.signal);
    return new Response(JSON.stringify({revision:'a'.repeat(64),records:[]}));
  };
  try {assert.deepEqual((await loadMapping('a/b?x')).records,[]);} finally {globalThis.fetch=previous;}
});

test('pending network or body reading ends with a visible timeout error',async()=>{
  const previous=globalThis.fetch;
  let signal:AbortSignal|null|undefined;
  globalThis.fetch=async(_,options)=>{signal=options?.signal;return await new Promise(()=>{});};
  try {
    await assert.rejects(mappingRequest('/pending',{},20),/조회가 지연/);
    assert.equal(signal?.aborted,true);
    globalThis.fetch=async()=>({text:()=>new Promise(()=>{})}) as unknown as Response;
    await assert.rejects(mappingRequest('/pending-body',{},20),/조회가 지연/);
    await assert.rejects(mappingRequest('/save',{method:'POST'},20),/저장되었을 수/);
  } finally {globalThis.fetch=previous;}
});

test('closing a mapping screen cancels its request instead of showing an error',async()=>{
  const previous=globalThis.fetch;
  globalThis.fetch=async()=>new Promise(()=>{});
  try {
    const controller=new AbortController();
    const result=mappingRequest('/pending',{signal:controller.signal});
    controller.abort();
    await assert.rejects(result,{name:'AbortError'});
  } finally {globalThis.fetch=previous;}
});

test('mapping reads retain server diagnostics and reject incompatible contracts',async()=>{
  const previous=globalThis.fetch;
  try {
    globalThis.fetch=async()=>new Response(JSON.stringify({detail:'CSV 경로 확인'}),{status:504});
    await assert.rejects(loadMapping('u1'),/CSV 경로 확인/);
    globalThis.fetch=async()=>new Response(JSON.stringify({records:'wrong'}));
    await assert.rejects(loadMapping('u1'),/응답 형식/);
    await assert.rejects(loadMappingQueue(),/응답 형식/);
  } finally {globalThis.fetch=previous;}
});

test('manager filters namesakes and other unmapped users without merging same-name accounts',()=>{
  const base={name:'동명',email:'a@example.invalid',division:'A',team:'가팀',position:'팀장',mapping:'미매칭',duplicateName:true};
  const users:MappingUser[]=[{...base,id:'u1'},{...base,id:'u2',email:'b@example.invalid',mapping:'매핑 완료'},
    {...base,id:'u3',name:'다른이름',duplicateName:false}];
  assert.deepEqual(mappingUsers(users,'',true,true).map(u=>u.id),['u1']);
  assert.deepEqual(mappingUsers(users,'',true,false).map(u=>u.id),['u1','u2']);
  assert.deepEqual(mappingUsers(users,'',false,true).map(u=>u.id),['u1','u3']);
  assert.deepEqual(mappingUsers(users,'b@example',true,false).map(u=>u.id),['u2']);
  assert.equal(mappingUsers(users,'가팀',false,false).length,3);
});
