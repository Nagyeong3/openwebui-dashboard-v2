import { request } from './api';

export type Identity = {id:string;name:string;email:string};
export type OrgRow = {key:string; id:string; name:string; division:string; team:string; position:string};
export type MappingOptions = {revision:string; records:OrgRow[]};
export type MappingUser = Identity & {division:string;team:string;position:string;mapping:string;duplicateName:boolean};
export type MappingQueue = {users:MappingUser[];duplicateUsers:number;unmappedUsers:number};

export function mappingUsers(users:MappingUser[],search:string,duplicateOnly:boolean,unmappedOnly:boolean) {
  const term=search.trim().toLocaleLowerCase();
  return users.filter(u=>(!duplicateOnly||u.duplicateName)&&(!unmappedOnly||u.mapping!=='매핑 완료')&&
    [u.id,u.name,u.email,u.division,u.team,u.position].join(' ').toLocaleLowerCase().includes(term));
}

// Bound both fetch and body reading, even when a proxy or a test transport ignores abort.
export async function mappingRequest(path:string, options:RequestInit={}, timeoutMs=15000):Promise<unknown> {
  const controller=new AbortController();
  const external=options.signal;
  let timer:ReturnType<typeof setTimeout>;
  let cancel:()=>void=()=>{};
  const deadline=new Promise<never>((_,reject)=>{
    cancel=()=>{controller.abort();reject(new DOMException('요청이 취소되었습니다.','AbortError'));};
    timer=setTimeout(()=>{
      reject(new Error(options.method==='POST'
        ?'저장 응답이 지연되고 있습니다. 저장되었을 수 있으니 명부를 새로고침하여 결과를 확인한 후 다시 시도하세요.'
        :'조직 명부 조회가 지연되고 있습니다. 서버 실행 상태와 조직 CSV 경로를 확인한 뒤 다시 시도하세요.'));
      controller.abort();
    },timeoutMs);
    external?.addEventListener('abort',cancel,{once:true});
    if(external?.aborted)cancel();
  });
  try {return await Promise.race([request(path,{...options,signal:controller.signal}),deadline]);}
  finally {clearTimeout(timer!);external?.removeEventListener('abort',cancel);}
}

const strings=(value:unknown,keys:string[])=>!!value&&typeof value==='object'&&keys.every(k=>typeof (value as Record<string,unknown>)[k]==='string');
export async function loadMapping(userId:string,signal?:AbortSignal):Promise<MappingOptions> {
  const value=await mappingRequest(`/api/dashboard/v2/organization/mapping?userId=${encodeURIComponent(userId)}`,{signal}) as MappingOptions;
  if(!value||typeof value.revision!=='string'||!Array.isArray(value.records)||
    !value.records.every(r=>strings(r,['key','id','name','division','team','position'])))throw new Error('조직 명부 응답 형식이 올바르지 않습니다. 백엔드와 프런트를 함께 업데이트하세요.');
  return value;
}
export async function loadMappingQueue(signal?:AbortSignal):Promise<MappingQueue> {
  const value=await mappingRequest('/api/dashboard/v2/organization/users',{signal}) as MappingQueue;
  if(!value||!Array.isArray(value.users)||!Number.isInteger(value.duplicateUsers)||!Number.isInteger(value.unmappedUsers)||
    !value.users.every(u=>strings(u,['id','name','email','division','team','position','mapping'])&&typeof u.duplicateName==='boolean'))throw new Error('조직 매핑 목록 응답 형식이 올바르지 않습니다. 백엔드와 프런트를 함께 업데이트하세요.');
  return value;
}
