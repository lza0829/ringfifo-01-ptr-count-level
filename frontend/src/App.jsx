import { useCallback, useEffect, useMemo, useState } from 'react'

const tabs = ['队册廊', '水位牌', '入队席', '出队席', '波迹屏', '综合哨', '演阵表', '机况条']

async function api(path, opts) {
  const res = await fetch(path, {
    headers: { 'Content-Type': 'application/json' },
    ...opts,
  })
  if (!res.ok) {
    const t = await res.text()
    throw new Error(t || res.statusText)
  }
  return res.json()
}

function Badge({ ok, text }) {
  return <span className={`badge ${ok ? 'ok' : 'bad'}`}>{text}</span>
}

function LevelGauge({ level, depth = 32 }) {
  const pct = Math.max(0, Math.min(100, ((Number(level) || 0) / depth) * 100))
  return (
    <div className="gauge-wrap">
      <div className="label">水位柱</div>
      <div className="gauge" aria-hidden="true">
        <div className="gauge-fill" style={{ height: `${pct}%` }} />
      </div>
      <div className="gauge-meta">{level ?? '-'} / {depth}</div>
    </div>
  )
}

function RoundBar({ bundle }) {
  if (!bundle || !bundle.轮次) return null
  const a = bundle.对齐 || {}
  const items = a.各项 || {}
  const dots = [
    ['轮次同号', '同轮号'],
    ['牌波同值', '水位牌＝波迹末行'],
    ['摘要同值', '导出摘要'],
    ['逐拍守恒', '逐拍占用对拍'],
    ['节点齐备', '剧本节点'],
    ['锁存清零', '综合哨锁存'],
    ['门闩全过', '机况五门'],
  ]
  const sceneName = bundle.牌?.场景名 || bundle.记录?.场景 || bundle.场景 || ''
  return (
    <div className={`round-bar ${a.四者勾齐 ? 'green' : 'red'}`}>
      <div className="rb-head">
        <span className="rb-title">勾齐轮 {bundle.轮次}</span>
        {sceneName && <span className="rb-scene">{sceneName}</span>}
        <span className={`badge ${a.四者勾齐 ? 'ok' : 'bad'}`}>
          {a.四者勾齐 ? '四者同轮勾齐 · 绿态' : '存在红面 · 红态'}
        </span>
      </div>
      <div className="rb-dots">
        {dots.map(([key, label]) => (
          <span key={key} className={`rb-dot ${items[key] ? 'ok' : 'bad'}`} title={label}>
            <i />{label}
          </span>
        ))}
      </div>
      {!a.四者勾齐 && Array.isArray(a.红态原因) && a.红态原因.length > 0 && (
        <ul className="rb-reasons">
          {a.红态原因.map((why, i) => <li key={i}>{why}</li>)}
        </ul>
      )}
    </div>
  )
}

export default function App() {
  const [tab, setTab] = useState('队册廊')
  const [busy, setBusy] = useState(false)
  const [flash, setFlash] = useState('')
  const [status, setStatus] = useState(null)
  const [catalog, setCatalog] = useState(null)
  const [level, setLevel] = useState(null)
  const [wave, setWave] = useState(null)
  const [limits, setLimits] = useState(null)
  const [synth, setSynth] = useState(null)
  const [drills, setDrills] = useState([])
  const [drillRows, setDrillRows] = useState([])
  const [exportText, setExportText] = useState('')
  const [roundBundle, setRoundBundle] = useState(null)
  const [scenarios, setScenarios] = useState([])
  const [scenSel, setScenSel] = useState('R08_HALF')

  const depthHint = useMemo(() => {
    if (roundBundle?.牌?.深度) return Number(roundBundle.牌.深度)
    const last = (wave?.节拍 || []).slice(-1)[0]
    if (!last) return 32
    if (last.深度档 === 0) return 8
    if (last.深度档 === 1) return 16
    return 32
  }, [wave, roundBundle])

  const refreshStatus = useCallback(async () => {
    setStatus(await api('/api/status'))
  }, [])

  const refreshRound = useCallback(async () => {
    try {
      const b = await api('/api/round/latest')
      if (b && b.轮次) setRoundBundle(b)
      return b
    } catch {
      return null
    }
  }, [])

  const loadTab = useCallback(
    async (name) => {
      setBusy(true)
      setFlash('')
      try {
        if (name === '机况条' || name === '队册廊') await refreshStatus()
        if (name === '队册廊') setCatalog(await api('/api/catalog'))
        if (name === '机况条') {
          const sc = await api('/api/round/scenarios')
          setScenarios(sc.场景 || [])
          await refreshRound()
        }
        if (name === '水位牌' || name === '入队席' || name === '出队席') {
          const b = await refreshRound()
          if (b?.轮次) {
            setLevel(await api(`/api/level?轮次=${encodeURIComponent(b.轮次)}`))
            setWave(await api(`/api/wave?轮次=${encodeURIComponent(b.轮次)}`))
          } else {
            setLevel(await api('/api/level'))
            setWave(await api('/api/wave'))
          }
        }
        if (name === '波迹屏') {
          const b = await refreshRound()
          if (b?.轮次) setWave(await api(`/api/wave?轮次=${encodeURIComponent(b.轮次)}`))
          else setWave(await api('/api/wave'))
        }
        if (name === '综合哨') {
          const b = await refreshRound()
          if (b?.轮次) {
            const r = await api(`/api/limits?轮次=${encodeURIComponent(b.轮次)}`)
            setLimits(r.门槛)
            if (b.综合) setSynth(b.综合)
          } else {
            const r = await api('/api/limits')
            setLimits(r.门槛)
          }
        }
        if (name === '演阵表') {
          const d = await api('/api/drills')
          setDrills(d.演阵 || [])
        }
      } catch (e) {
        setFlash(String(e.message || e))
      } finally {
        setBusy(false)
      }
    },
    [refreshStatus, refreshRound],
  )

  useEffect(() => {
    loadTab(tab)
  }, [tab, loadTab])

  useEffect(() => {
    refreshStatus().catch(() => {})
  }, [refreshStatus])

  async function runSim() {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/sim/run', { method: 'POST' })
      setLevel({
        水位: r.仿真?.末态水位,
        满: r.仿真?.末态满,
        空: r.仿真?.末态空,
        仿真通过: r.仿真?.通过,
        说明: r.仿真?.日志摘要,
      })
      setWave({ 节拍: r.仿真?.节拍 || [], 摘要: r.仿真?.日志摘要, 通过: r.仿真?.通过 })
      setLimits(r.门槛)
      setFlash(r.仿真?.通过 ? `仿真通过 · ${r.仿真?.耗时毫秒} ms` : `仿真未过 · ${r.仿真?.日志摘要}`)
      await refreshStatus()
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function runSynth() {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/synth/run', { method: 'POST' })
      setSynth(r.综合)
      setLimits(r.门槛)
      setFlash(r.综合?.通过 ? `综合通过 · 锁存告警 ${r.综合?.锁存告警}` : r.综合?.说明)
      await refreshStatus()
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function runDrill(code) {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/drill/run', {
        method: 'POST',
        body: JSON.stringify({ 编号: code }),
      })
      setDrillRows((prev) => [r.结果, ...prev].slice(0, 20))
      setLimits(r.门槛)
      setFlash(`${r.结果.标题} · ${r.结果.核对通过 ? '核对通过' : '未过'}`)
      await refreshStatus()
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function runAllDrills() {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/drill/run-all', { method: 'POST' })
      setDrillRows(r.明细 || [])
      setLimits(r.门槛)
      setFlash(`整批演阵 · 未过 ${r.未过条数} · 耗时 ${r.耗时毫秒} ms`)
      await refreshStatus()
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function runRound() {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/round/run', {
        method: 'POST',
        body: JSON.stringify({ 场景: scenSel, 顺序: '页面勾齐轮' }),
      })
      setRoundBundle(r)
      if (r.牌) {
        setLevel({
          水位: r.牌.水位, 满: r.牌.满, 空: r.牌.空,
          仿真通过: r.牌.仿真通过, 说明: r.牌.说明,
        })
      }
      if (r.仿真) {
        setWave({
          轮次: r.轮次, 节拍: r.仿真.节拍 || [], 摘要: r.仿真.日志摘要,
          通过: r.仿真.通过, 对拍: r.仿真.对拍,
        })
      }
      if (r.门槛) setLimits(r.门槛)
      if (r.综合) setSynth(r.综合)
      setExportText(r.导出?.正文 || '')
      setFlash(r.对齐?.四者勾齐
        ? `勾齐轮 ${r.轮次} · 四者同轮勾齐 · 仿真 ${r.仿真?.耗时毫秒}ms / 综合 ${r.综合?.耗时毫秒}ms`
        : `勾齐轮 ${r.轮次} · 有红面：${(r.对齐?.红态原因 || []).join('；')}`)
      await refreshStatus()
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function exportSummary() {
    setBusy(true)
    setFlash('')
    try {
      const rid = roundBundle?.轮次
      const path = rid ? `/api/export/summary?轮次=${encodeURIComponent(rid)}` : '/api/export/summary'
      const r = await api(path)
      setExportText(r.正文 || '')
      if (r.对齐) setRoundBundle((prev) => ({ ...(prev || {}), ...r }))
      setFlash(r.整包通过 ? '摘要已导出 · 四者同轮勾齐' : '摘要已导出 · 仍有门未过')
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  const headCopy = {
    队册廊: '三套环深入册。点开水位牌看柱位，再到波迹屏对节拍。',
    水位牌: '满、空与当前水位。有勾齐轮时本牌只取该轮波迹末行权威读数，柱深按本轮档位。',
    入队席: '写口激励看水位是否抬升；满时不得再涨。勾齐轮场景含五写入队与满态守恒。',
    出队席: '读口激励看水位是否回落；空时不得再降。勾齐轮场景含半出队回落。',
    波迹屏: '仿真节拍时间线与逐拍占用对拍。水位列与占用列必须每拍相等，末行即水位牌读数。',
    综合哨: '综合锁存检查与耗时门闩。锁存告警必须清零；任一门红整次未完成。',
    演阵表: '内置满空与水位演阵。跑完再回综合哨核对。',
    机况条: '服务计数、工具链就绪与耗时公示上限。每轮结束仿真/综合次数须上升；下方可执行勾齐轮。',
  }

  const showRoundBar = ['水位牌', '入队席', '出队席', '波迹屏', '综合哨', '机况条'].includes(tab)

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand-mark">
          <div className="brand-mark-text">
            <h1>环队</h1>
            <span>同步环形队列观测台 · 四者同轮勾齐</span>
          </div>
        </div>
        <div className="live-chips">
          <span className={`chip ${status?.仿真器就绪 ? 'on' : 'off'}`}>
            仿真器 {status?.仿真器就绪 ? '就绪' : '未就绪'}
          </span>
          <span className={`chip ${status?.综合器就绪 ? 'on' : 'off'}`}>
            综合器 {status?.综合器就绪 ? '就绪' : '未就绪'}
          </span>
          <span className="chip">仿真 {status?.仿真次数 ?? 0}</span>
          <span className="chip">综合 {status?.综合次数 ?? 0}</span>
          {status?.当前轮次 && <span className="chip on">当前轮 {status.当前轮次}</span>}
        </div>
      </header>

      <div className="workspace">
        <nav className="rail" aria-label="观测面">
          {tabs.map((name) => (
            <button
              key={name}
              type="button"
              className={tab === name ? 'on' : ''}
              onClick={() => setTab(name)}
            >
              {name}
            </button>
          ))}
        </nav>

        <main className="stage">
          <div className="stage-head">
            <div>
              <h2>{tab}</h2>
              <p>{headCopy[tab]}</p>
            </div>
            <div className="ops">
              {(tab === '水位牌' || tab === '入队席' || tab === '出队席' || tab === '波迹屏') && (
                <button className="btn" disabled={busy} onClick={runSim}>跑整包仿真</button>
              )}
              {tab === '综合哨' && (
                <>
                  <button className="btn" disabled={busy} onClick={runSynth}>跑综合</button>
                  <button className="btn ghost" disabled={busy} onClick={runSim}>跑仿真</button>
                </>
              )}
              {(tab === '波迹屏' || tab === '综合哨') && (
                <button className="btn ghost" disabled={busy} onClick={exportSummary}>导出队况摘要</button>
              )}
              {tab === '演阵表' && (
                <button className="btn" disabled={busy} onClick={runAllDrills}>跑全部演阵</button>
              )}
              <button className="btn ghost" disabled={busy} onClick={() => loadTab(tab)}>刷新本面</button>
            </div>
          </div>

          {showRoundBar && <RoundBar bundle={roundBundle} />}

          {tab === '队册廊' && (
            <div className="slot-grid">
              {(catalog?.实例 || []).map((p) => (
                <article className="slot" key={p.编号}>
                  <span className="code">{p.编号}</span>
                  <strong>{p.队名}</strong>
                  <dl>
                    <dt>深度</dt><dd>{p.深度}</dd>
                    <dt>位宽</dt><dd>{p.位宽}</dd>
                    <dt>几乎满线</dt><dd>{p.几乎满线}</dd>
                    <dt>几乎空线</dt><dd>{p.几乎空线}</dd>
                  </dl>
                  <p className="note">{p.说明}</p>
                </article>
              ))}
            </div>
          )}

          {(tab === '水位牌' || tab === '入队席' || tab === '出队席') && (
            <div className="layout-split">
              <LevelGauge level={level?.水位} depth={depthHint} />
              <div>
                <div className="meter-row">
                  <div className="meter">
                    <span className="k">水位</span>
                    <span className="v">{level?.水位 ?? '-'}</span>
                  </div>
                  <div className="meter">
                    <span className="k">{tab === '出队席' ? '空' : '满'}</span>
                    <span className="v">{tab === '出队席' ? (level?.空 ?? '-') : (level?.满 ?? '-')}</span>
                  </div>
                  <div className="meter">
                    <span className="k">仿真</span>
                    <span className={`v ${level?.仿真通过 ? 'ok' : 'bad'}`}>
                      {level?.仿真通过 ? '通过' : '未过/未知'}
                    </span>
                  </div>
                </div>
                {roundBundle?.牌?.对拍拍数 && (
                  <p className="note">
                    本轮 {roundBundle.牌.对拍拍数} 拍逐拍对拍，不一致 {roundBundle.牌.对拍不一致数} 处；
                    水位牌读数 {roundBundle.牌.水位} ＝ 波迹末行占用。
                  </p>
                )}
                <p className="note">
                  {tab === '入队席' && '对照波迹屏里写使能=是的节拍，核对水位是否按入队上升（只写 +1）。'}
                  {tab === '出队席' && '对照波迹屏里读使能=是的节拍，核对水位是否按出队下降（只读 -1）。'}
                  {tab === '水位牌' && (level?.说明 || '尚未跑勾齐轮时，打开本面会取最近一次仿真末态。')}
                </p>
              </div>
            </div>
          )}

          {tab === '波迹屏' && (
            <>
              <p className="note">{wave?.摘要}</p>
              {wave?.对拍 && (
                <p className={`note ${wave.对拍.全部一致 ? 'ok-text' : 'bad-text'}`}>
                  独立参考模型逐拍对拍：共 {wave.对拍.逐拍守恒?.length || (wave.节拍 || []).length} 拍，
                  不一致 {wave.对拍.不一致数} 处；每拍占用必须等于水位读数。
                </p>
              )}
              <div className="wave-board">
                <table>
                  <thead>
                    <tr>
                      <th>节拍</th>
                      <th>深度档</th>
                      <th>写</th>
                      <th>写数据</th>
                      <th>读</th>
                      <th>读数据</th>
                      <th>满</th>
                      <th>空</th>
                      <th>水位</th>
                      <th>占用(对拍)</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(wave?.节拍 || []).slice(-60).map((r) => {
                      const occ = r.参考占用 ?? r.水位
                      const match = r.参考占用 == null || r.参考占用 === r.水位
                      return (
                        <tr key={`${r.节拍}-${r.深度档}-${r.写数据}-${r.读数据}`} className={match ? '' : 'row-mismatch'}>
                          <td>{r.节拍}</td>
                          <td>{r.深度档}</td>
                          <td>{r.写使能}</td>
                          <td>{r.写数据}</td>
                          <td>{r.读使能}</td>
                          <td>{r.读数据}</td>
                          <td>{r.满}</td>
                          <td>{r.空}</td>
                          <td>{r.水位}</td>
                          <td className={match ? 'occ-ok' : 'occ-bad'}>{occ}</td>
                        </tr>
                      )
                    })}
                    {!(wave?.节拍 || []).length && (
                      <tr><td colSpan={10}>尚未跑仿真，或节拍为空。可在机况条执行勾齐轮。</td></tr>
                    )}
                  </tbody>
                </table>
              </div>
              {exportText && <div className="export-box">{exportText}</div>}
            </>
          )}

          {tab === '综合哨' && (
            <>
              {synth && (
                <div className="meter-row">
                  <div className="meter">
                    <span className="k">锁存告警</span>
                    <span className={`v ${synth.锁存告警 ? 'bad' : 'ok'}`}>{synth.锁存告警}</span>
                  </div>
                  <div className="meter">
                    <span className="k">综合耗时</span>
                    <span className="v">{synth.耗时毫秒} ms</span>
                  </div>
                  <div className="meter">
                    <span className="k">综合结论</span>
                    <span className={`v ${synth.通过 ? 'ok' : 'bad'}`}>{synth.通过 ? '无锁存' : '有告警'}</span>
                  </div>
                </div>
              )}
              <table className="plain-table">
                <thead>
                  <tr>
                    <th>门闩</th>
                    <th>结果</th>
                    <th>说明</th>
                  </tr>
                </thead>
                <tbody>
                  {limits &&
                    Object.entries(limits).map(([k, g]) => (
                      <tr key={k}>
                        <td>{k}</td>
                        <td><Badge ok={!!g.通过} text={g.通过 ? '通过' : '未过'} /></td>
                        <td>{g.说明}</td>
                      </tr>
                    ))}
                </tbody>
              </table>
              {exportText && <div className="export-box">{exportText}</div>}
            </>
          )}

          {tab === '演阵表' && (
            <div className="twin">
              <table className="plain-table">
                <thead>
                  <tr>
                    <th>编号</th>
                    <th>标题</th>
                    <th>期望</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {drills.map((d) => (
                    <tr key={d.编号}>
                      <td>{d.编号}</td>
                      <td>
                        <div>{d.标题}</div>
                        <div className="note">{d.说明}</div>
                      </td>
                      <td>{d.期望}</td>
                      <td>
                        <button className="btn ghost" disabled={busy} onClick={() => runDrill(d.编号)}>
                          跑演阵
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <div>
                <h2 style={{ margin: '0 0 0.55rem', fontSize: '1.1rem' }}>最近结果</h2>
                {!drillRows.length && <p className="note">尚未跑演阵。</p>}
                <table className="plain-table">
                  <thead>
                    <tr>
                      <th>编号</th>
                      <th>结果</th>
                      <th>说明</th>
                    </tr>
                  </thead>
                  <tbody>
                    {drillRows.map((r, i) => (
                      <tr key={`${r.编号}-${i}`}>
                        <td>{r.编号}</td>
                        <td><Badge ok={!!r.核对通过} text={r.核对通过 ? '通过' : '未过'} /></td>
                        <td>{r.说明}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {tab === '机况条' && status && (
            <>
              <div className="meter-row">
                <div className="meter"><span className="k">仿真次数</span><span className="v">{status.仿真次数}</span></div>
                <div className="meter"><span className="k">综合次数</span><span className="v">{status.综合次数}</span></div>
                <div className="meter"><span className="k">演阵次数</span><span className="v">{status.演阵次数}</span></div>
                <div className="meter"><span className="k">进程异常</span><span className={`v ${status.进程异常 ? 'bad' : 'ok'}`}>{status.进程异常}</span></div>
                <div className="meter">
                  <span className="k">仿真器</span>
                  <span className={`v ${status.仿真器就绪 ? 'ok' : 'bad'}`}>
                    {status.仿真器就绪 ? '就绪' : '未就绪'}
                  </span>
                </div>
                <div className="meter">
                  <span className="k">综合器</span>
                  <span className={`v ${status.综合器就绪 ? 'ok' : 'bad'}`}>
                    {status.综合器就绪 ? '就绪' : '未就绪'}
                  </span>
                </div>
              </div>
              <div className="meter-row limit-row">
                <div className="meter">
                  <span className="k">仿真耗时公示上限</span>
                  <span className="v">{status.仿真耗时上限毫秒 ?? '-'} <small>ms</small></span>
                </div>
                <div className="meter">
                  <span className="k">综合耗时公示上限</span>
                  <span className="v">{status.综合耗时上限毫秒 ?? '-'} <small>ms</small></span>
                </div>
                <div className="meter">
                  <span className="k">勾齐轮留档</span>
                  <span className="v">{status.勾齐轮数 ?? 0} <small>轮</small></span>
                </div>
              </div>
              <div className="round-console">
                <h3>勾齐轮控制台</h3>
                <p className="note">
                  选择浅/中/深场景执行：后端真实编译运行 iverilog 勾齐轮测试台与 yosys 综合，
                  生成同一轮次的水位牌、波迹（含独立占用对拍）、导出摘要与综合哨判定。
                </p>
                <div className="rc-row">
                  <select className="rc-select" value={scenSel} onChange={(e) => setScenSel(e.target.value)}>
                    {scenarios.map((s) => (
                      <option key={s.编号} value={s.编号}>
                        {s.编号} · {s.标题}（轮末收口 {s.收口水位}）
                      </option>
                    ))}
                  </select>
                  <button className="btn" disabled={busy} onClick={runRound}>执行勾齐轮</button>
                  <button className="btn ghost" disabled={busy} onClick={refreshRound}>刷新最新轮</button>
                </div>
                {exportText && tab === '机况条' && <div className="export-box">{exportText}</div>}
              </div>
            </>
          )}

          {flash && <p className="flash">{flash}</p>}
        </main>
      </div>
    </div>
  )
}
