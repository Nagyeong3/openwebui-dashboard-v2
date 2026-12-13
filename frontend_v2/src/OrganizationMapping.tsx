import { useEffect, useState } from 'react';
import { request } from './api';
import type { Person } from './live-api';

type Row = {key:string; id:string; name:string; division:string; team:string; position:string};
type Options = {revision:string; records:Row[]};

export default function OrganizationMapping({person,onSaved}:{person:Person;onSaved:()=>void}) {
  const [opened,setOpened] = useState(false);
  const [data,setData] = useState<Options|null>(null);
  const [search,setSearch] = useState(person.name);
  const [selected,setSelected] = useState('');
  const [error,setError] = useState('');
  const [busy,setBusy] = useState(false);
  const [reload,setReload] = useState(0);
  useEffect(()=>{
    if(!opened) return;
    const controller = new AbortController();
    setData(null); setError(''); setSelected('');
    request(`/api/dashboard/v2/organization/mapping?userId=${encodeURIComponent(person.id)}`,{signal:controller.signal})
      .then((value:Options)=>{
        if(controller.signal.aborted) return;
        setData(value);
        const bound=value.records.filter(r=>r.id===person.id);
        if(bound.length===1) setSelected(bound[0].key);
      })
      .catch(e=>{if(!controller.signal.aborted)setError(e instanceof Error?e.message:'명부를 불러오지 못했습니다.');});
    return ()=>controller.abort();
  },[opened,person.id,reload]);
  async function save() {
    if(!data||selected==='') return;
    setBusy(true);setError('');
    try {
      await request('/api/dashboard/v2/organization/mapping',{
        method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({userId:person.id,rowKey:selected,revision:data.revision}),
      });
      onSaved();
    } catch(e) {setError(e instanceof Error?e.message:'조직 매핑을 저장하지 못했습니다.');}
    finally {setBusy(false);}
  }
  if(!opened) return <button className="button" onClick={()=>setOpened(true)}>조직 직접 지정 · 동명이인 연결</button>;
  const needle=search.trim().toLocaleLowerCase();
  const visible=data?.records.filter(r=>[r.name,r.division,r.team,r.position,r.id].join(' ').toLocaleLowerCase().includes(needle))||[];
  const chosen=data?.records.find(r=>r.key===selected);
  return <section className="organization-mapping" aria-label="조직 직접 지정">
    <h3>조직 직접 지정</h3>
    <p>이메일과 사용자 ID로 계정을 확인하고, 연결할 조직 명부 행을 선택하세요.</p>
    <p className="mapping-account"><strong>{person.name}</strong><br/>{person.email||'이메일 없음'}<br/>{person.id}</p>
    <label>명부 검색<input value={search} onChange={e=>setSearch(e.target.value)} placeholder="이름, 본부, 팀 또는 사용자 ID" disabled={busy}/></label>
    {!data&&!error&&<p role="status">조직 명부를 불러오는 중입니다.</p>}
    {data&&<>
      <div className="mapping-rows" role="group" aria-label="조직 명부 후보">
        {visible.map(row=>{
          const unavailable=!!row.id&&row.id!==person.id;
          return <label className={`mapping-row ${selected===row.key?'chosen':''}`} key={row.key}>
            <input type="radio" name="organization-row" value={row.key} checked={selected===row.key} disabled={busy||unavailable} onChange={()=>setSelected(row.key)}/>
            <span><strong>{row.name||'이름 없음'}</strong><br/>{row.division||'본부 없음'} · {row.team||'팀 없음'} · {row.position||'직급 없음'}<br/>
            <small>{unavailable?'다른 계정에 연결됨: ':row.id?'현재 계정에 연결됨: ':'연결된 사용자 ID 없음'}{row.id}</small></span>
          </label>;
        })}
        {!visible.length&&<p>검색 결과가 없습니다. 검색어를 지우면 전체 명부를 볼 수 있습니다.</p>}
      </div>
      {chosen&&<p role="status">선택: {chosen.name} · {chosen.division} · {chosen.team} · {chosen.position}</p>}
      <p className="detail-note">저장하면 설정된 조직 CSV의 사용자 ID 열에 반영됩니다. 기존 파일은 자동 백업되며, 조직·사용량 표시는 다시 수집하지 않아도 갱신됩니다.</p>
    </>}
    {error&&<p role="alert" className="mapping-error">{error}</p>}
    <div className="mapping-actions">
      <button className="button" disabled={busy||!data||selected===''} onClick={save}>{busy?'저장 중…':'선택한 조직으로 저장'}</button>
      <button className="button" disabled={busy} onClick={()=>setReload(x=>x+1)}>명부 새로고침</button>
      <button className="button" disabled={busy} onClick={()=>setOpened(false)}>취소</button>
    </div>
  </section>;
}
