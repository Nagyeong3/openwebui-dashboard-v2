import {useEffect,useState} from 'react';
import {Modal} from './components';
import OrganizationMapping from './OrganizationMapping';
import {loadMappingQueue,mappingUsers,type MappingQueue} from './organization-api';

export default function OrganizationManager({onClose,onSaved}:{onClose:()=>void;onSaved:()=>void}) {
  const [data,setData]=useState<MappingQueue|null>(null);
  const [error,setError]=useState('');
  const [revision,setRevision]=useState(0);
  const [search,setSearch]=useState('');
  const [duplicateOnly,setDuplicateOnly]=useState(true);
  const [unmappedOnly,setUnmappedOnly]=useState(true);
  const [selected,setSelected]=useState('');
  const [notice,setNotice]=useState('');
  useEffect(()=>{
    const controller=new AbortController();
    setError('');setData(null);
    loadMappingQueue(controller.signal).then(value=>{if(!controller.signal.aborted)setData(value);})
      .catch(e=>{if(!controller.signal.aborted)setError(e instanceof Error?e.message:'목록을 불러오지 못했습니다.');});
    return ()=>controller.abort();
  },[revision]);
  const rows=mappingUsers(data?.users||[],search,duplicateOnly,unmappedOnly);
  const person=data?.users.find(u=>u.id===selected);
  return <Modal title="동명이인·미매핑 관리" onClose={onClose} wide>
    <p>OpenWebUI 사용자 명부의 동명이인과 미매핑 사용자를 모아 표시합니다. 기간·사용량과 관계없이 0건 사용자도 포함합니다.</p>
    {data&&<p className="mapping-summary">동명이인 계정 <strong>{data.duplicateUsers}명</strong> · 전체 미매핑 <strong>{data.unmappedUsers}명</strong></p>}
    <div className="mapping-manager-toolbar">
      <label>사용자 검색<input aria-label="매핑 대상 사용자 검색" value={search} onChange={e=>setSearch(e.target.value)} placeholder="이름, 이메일, 사용자 ID 또는 팀"/></label>
      <label><input type="checkbox" checked={duplicateOnly} onChange={e=>setDuplicateOnly(e.target.checked)}/>동명이인만 보기</label>
      <label><input type="checkbox" checked={unmappedOnly} onChange={e=>setUnmappedOnly(e.target.checked)}/>미매핑만 보기</label>
      <button className="button" onClick={()=>setRevision(r=>r+1)}>목록 새로고침</button>
    </div>
    {notice&&<p role="status" className="mapping-saved">{notice}</p>}
    {!data&&!error&&<p role="status">동명이인·미매핑 목록을 불러오는 중입니다.</p>}
    {error&&<p role="alert" className="mapping-error">{error}</p>}
    {data&&<div className="mapping-manager-grid">
      <div>
        <p>현재 조건 <strong>{rows.length}명</strong> · 다른 미매핑 사용자는 ‘동명이인만 보기’를 해제하면 표시됩니다.</p>
        <div className="mapping-manager-table"><table>
          <thead><tr><th>계정 · 이메일 · ID</th><th>현재 조직</th><th>매핑 상태</th></tr></thead>
          <tbody>{rows.map(user=><tr key={user.id} className={selected===user.id?'mapping-selected':''}>
            <td><button className="mapping-user-button" onClick={()=>{setSelected(user.id);setNotice('');}} aria-label={`${user.name} ${user.email} 조직 지정`}>
              <strong>{user.name||'이름 없음'}</strong><span>{user.email||'이메일 없음'}</span><span>{user.id}</span><span className="mapping-user-action">조직 지정 →</span>
            </button></td>
            <td>{user.division}<br/>{user.team}<br/>{user.position}</td>
            <td>{user.mapping}{user.duplicateName&&<span className="mapping-duplicate">동명이인</span>}</td>
          </tr>)}</tbody>
        </table>
        {!rows.length&&<p>현재 조건에 해당하는 사용자가 없습니다. 검색어와 보기 조건을 확인하세요.</p>}
        </div>
      </div>
      <div className="mapping-manager-editor">
        {person?<OrganizationMapping key={person.id} person={person} initiallyOpen onSaved={()=>{
          setNotice(`${person.name} (${person.email||person.id})의 조직을 CSV에 저장했습니다.`);
          setSelected('');setRevision(r=>r+1);onSaved();
        }}/>:<p className="mapping-prompt">목록에서 사용자를 선택하면 이곳에서 이메일·ID를 확인하고 조직을 직접 지정할 수 있습니다.</p>}
      </div>
    </div>}
  </Modal>;
}
