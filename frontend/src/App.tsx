import { useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode, type RefObject } from 'react';
import QRCode from 'qrcode';
import type { IScannerControls } from '@zxing/browser';
import { api, type MedicalRecord, type Patient, type PatientBundle, type PatientImportInput, type PatientImportReport, type PatientInput, type PatientUpdateInput, type QrGrant, type QrResult, type Role, type Session, type StoredQr, type SyntheticRecordInput, type Verification } from './api';

type Page = 'overview' | 'patients' | 'records' | 'patients-import' | 'qr' | 'ledgers' | 'migration' | 'integrity';
type Banner = { kind: 'success' | 'error' | 'info'; text: string } | null;
type PublicQrAccess = { state: 'loading' } | { state: 'loaded'; result: QrResult } | { state: 'error'; message: string };

const navigation: { id: Page; label: string; roles?: Role[] }[] = [
  { id: 'overview', label: 'Overview' },
  { id: 'patients', label: 'Patient directory', roles: ['doctor', 'hospital_admin'] },
  { id: 'patients-import', label: 'Bulk patient import', roles: ['hospital_admin'] },
  { id: 'records', label: 'Patient records', roles: ['patient', 'doctor', 'hospital_admin'] },
  { id: 'qr', label: 'QR access' },
  { id: 'ledgers', label: 'Ledger explorer' },
  { id: 'migration', label: 'Legacy import', roles: ['hospital_admin'] },
  { id: 'integrity', label: 'Integrity lab', roles: ['hospital_admin'] },
];
const qrScopes = ['patient:read', 'records:read'];

function displayDate(value?: string) {
  if (!value) return '—';
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value));
}

function tokenFromValue(value: string) {
  const trimmed = value.trim();
  if (!trimmed) return '';
  try {
    const url = new URL(trimmed);
    return new URLSearchParams(url.hash.replace(/^#/, '')).get('token') || trimmed;
  } catch {
    return trimmed.startsWith('#') ? new URLSearchParams(trimmed.slice(1)).get('token') || '' : trimmed;
  }
}

function App() {
  const [health, setHealth] = useState<'checking' | 'online' | 'offline'>('checking');
  const [session, setSession] = useState<Session | null>(null);
  const [page, setPage] = useState<Page>('overview');
  const [banner, setBanner] = useState<Banner>(null);
  const [busy, setBusy] = useState(false);
  const [username, setUsername] = useState('patient-demo');
  const [password, setPassword] = useState('');
  const [patients, setPatients] = useState<Patient[]>([]);
  const [patientImportFormat, setPatientImportFormat] = useState<'csv' | 'json'>('csv');
  const [patientImportContent, setPatientImportContent] = useState('');
  const [patientImportSource, setPatientImportSource] = useState('Fictional clinic export');
  const [patientImportKey, setPatientImportKey] = useState(() => crypto.randomUUID());
  const [patientImportReport, setPatientImportReport] = useState<PatientImportReport | null>(null);
  const [patientImportPreviewed, setPatientImportPreviewed] = useState(false);
  const [datasetCounts, setDatasetCounts] = useState<{ patients: number; records: number } | null>(null);
  const [patientId, setPatientId] = useState('PAT-1001');
  const [bundle, setBundle] = useState<PatientBundle | null>(null);
  const [verification, setVerification] = useState<Verification | null>(null);
  const [ledgerKind, setLedgerKind] = useState<'medical' | 'audit'>('medical');
  const [ledgerRows, setLedgerRows] = useState<Record<string, unknown>[]>([]);
  const [historyRows, setHistoryRows] = useState<Record<string, unknown>[]>([]);
  const [checkpointRows, setCheckpointRows] = useState<Record<string, unknown>[]>([]);
  const [qrCredentials, setQrCredentials] = useState<StoredQr[]>([]);
  const [qrGrant, setQrGrant] = useState<QrGrant | null>(null);
  const [qrImage, setQrImage] = useState('');
  const [qrInput, setQrInput] = useState('');
  const [qrResult, setQrResult] = useState<QrResult | null>(null);
  const [publicQrAccess, setPublicQrAccess] = useState<PublicQrAccess | null>(() =>
    window.location.pathname === '/access' && tokenFromValue(window.location.hash) ? { state: 'loading' } : null,
  );
  const [scanning, setScanning] = useState(false);
  const [migrationFormat, setMigrationFormat] = useState<'csv' | 'json' | 'fhir'>('csv');
  const [migrationText, setMigrationText] = useState('');
  const [migrationFile, setMigrationFile] = useState('');
  const [migrationResult, setMigrationResult] = useState<Record<string, unknown> | null>(null);
  const [tamperRecord, setTamperRecord] = useState('REC-1001-01');
  const [tamperVerification, setTamperVerification] = useState<Verification | null>(null);
  const [tamperActive, setTamperActive] = useState(false);
  const videoRef = useRef<HTMLVideoElement>(null);
  const scannerRef = useRef<IScannerControls | null>(null);
  const publicQrStarted = useRef(false);
  const visibleNavigation = useMemo(() => navigation.filter(item => !item.roles || (session && item.roles.includes(session.user.role))), [session]);

  useEffect(() => {
    let active = true;
    const check = () => api.health().then(() => active && setHealth('online')).catch(() => active && setHealth('offline'));
    void check();
    const interval = window.setInterval(check, 15000);
    return () => { active = false; window.clearInterval(interval); };
  }, []);

  useEffect(() => {
    const token = tokenFromValue(window.location.hash);
    if (token && window.location.pathname === '/access' && !publicQrStarted.current) {
      publicQrStarted.current = true;
      window.history.replaceState(null, '', `${window.location.pathname}${window.location.search}`);
      void api.validateQr(undefined, token)
        .then(result => setPublicQrAccess({ state: 'loaded', result }))
        .catch(error => setPublicQrAccess({ state: 'error', message: error instanceof Error ? error.message : 'The QR access could not be validated.' }));
    }
  }, []);

  useEffect(() => {
    let active = true;
    if (!scanning || !videoRef.current) return () => undefined;
    void import('@zxing/browser').then(({ BrowserQRCodeReader }) => {
      if (!active || !videoRef.current) return;
      const reader = new BrowserQRCodeReader();
      return reader.decodeFromVideoDevice(undefined, videoRef.current, (result, _error, controls) => {
        scannerRef.current = controls;
        if (result) {
          const value = result.getText();
          setQrInput(tokenFromValue(value));
          setBanner({ kind: 'success', text: 'QR scanned. Validate it to retrieve the permitted demo data.' });
          controls.stop();
          scannerRef.current = null;
          if (active) setScanning(false);
        }
      }).then(controls => {
        scannerRef.current = controls;
        if (!active) { controls.stop(); scannerRef.current = null; }
      });
    }).catch(() => {
      if (active) {
        setScanning(false);
        setBanner({ kind: 'error', text: 'Camera unavailable. Paste the QR access URL or token instead.' });
      }
    });
    return () => { active = false; scannerRef.current?.stop(); scannerRef.current = null; };
  }, [scanning]);

  useEffect(() => {
    let active = true;
    if (!qrGrant) { setQrImage(''); return; }
    void QRCode.toDataURL(qrGrant.access_url, { width: 256, margin: 2, errorCorrectionLevel: 'M' })
      .then(value => active && setQrImage(value))
      .catch(() => active && setBanner({ kind: 'error', text: 'Could not render the QR code.' }));
    return () => { active = false; };
  }, [qrGrant]);

  useEffect(() => {
    if (session?.user.role === 'patient' && session.user.patient_id) {
      setPatientId(session.user.patient_id);
      void loadBundle(session, session.user.patient_id);
      void api.qrCredentials(session.token, session.user.patient_id).then(value => setQrCredentials(value.items)).catch(() => undefined);
    }
  }, [session]);

  async function run<T>(operation: () => Promise<T>, done: (value: T) => void, success?: string | ((value: T) => string)) {
    setBusy(true);
    setBanner(null);
    try {
      const value = await operation();
      done(value);
      if (success) setBanner({ kind: 'success', text: typeof success === 'string' ? success : success(value) });
      return value;
    } catch (error) {
      setBanner({ kind: 'error', text: error instanceof Error ? error.message : 'The request failed.' });
      return null;
    } finally { setBusy(false); }
  }

  async function loadBundle(activeSession: Session, id: string) {
    setPatientId(id);
    setBundle(null);
    setVerification(null);
    return run(() => api.bundle(activeSession.token, id), value => {
      setBundle(value);
      setVerification(value.verification);
      setHistoryRows([]);
      setLedgerRows([]);
    }, 'Patient timeline loaded. Integrity status is shown separately.');
  }

  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const result = await run(() => api.login(username, password), value => {
      setSession({ token: value.access_token, user: value.user });
      setPassword('');
      setPage(qrInput ? 'qr' : value.user.role === 'patient' ? 'records' : 'overview');
    }, 'Signed in. Session stays in this browser tab only.');
    if (result) setPassword('');
  }

  async function loadDirectory() {
    if (!session) return;
    await run(() => api.patients(session.token), value => setPatients(value.items), 'Patient directory loaded.');
  }

  async function createPatient(input: PatientInput): Promise<boolean> {
    if (!session) return false;
    const result = await run(() => api.createPatient(session.token, input), value => {
      setPatientId(value.patient_id);
      setPage('records');
    }, value => `Created ${value.display_name} (${value.patient_id}) with an encrypted profile and signed registration event.`);
    if (result) {
      await loadDirectory();
      await loadBundle(session, result.patient_id);
    }
    return Boolean(result);
  }

  async function updatePatient(input: PatientUpdateInput): Promise<boolean> {
    if (!session || !bundle) return false;
    const result = await run(() => api.updatePatient(session.token, bundle.patient.patient_id, input), () => undefined,
      'Patient profile version saved; the previous profile remains available in history.');
    if (result) await loadBundle(session, bundle.patient.patient_id);
    return Boolean(result);
  }

  async function previewPatientBatch() {
    if (!session) return;
    const input: PatientImportInput = { source_format: patientImportFormat, source_system: patientImportSource,
      content: patientImportContent, synthetic: true, idempotency_key: patientImportKey };
    const result = await run(() => api.previewPatientImport(session.token, input), value => {
      setPatientImportReport(value);
      setPatientImportPreviewed(true);
    }, 'Preview complete. Check valid, duplicate, and rejected rows before importing.');
    if (result) setPatientImportPreviewed(true);
  }

  async function importPatientBatch() {
    if (!session) return;
    const input: PatientImportInput = { source_format: patientImportFormat, source_system: patientImportSource,
      content: patientImportContent, synthetic: true, idempotency_key: patientImportKey };
    const result = await run(() => api.importPatients(session.token, input), value => setPatientImportReport(value),
      value => `Import ${value.status}: ${value.imported ?? 0} created, ${value.duplicates ?? 0} duplicates, ${value.rejected ?? 0} rejected.`);
    if (result) await loadDirectory();
  }

  async function choosePatient(id: string) {
    setPatientId(id);
    setTamperRecord(`REC-${id.slice(-4)}-01`);
    if (session) await loadBundle(session, id);
  }

  async function createPatientRecord(input: SyntheticRecordInput): Promise<boolean> {
    if (!session) return false;
    const result = await run(() => api.createRecord(session.token, patientId, input), () => undefined, 'Synthetic record created and added to both ledgers.');
    if (result) await loadBundle(session, patientId);
    return Boolean(result);
  }

  async function amendPatientRecord(recordId: string, input: SyntheticRecordInput): Promise<boolean> {
    if (!session) return false;
    const result = await run(() => api.amendRecord(session.token, patientId, recordId, input), () => undefined, 'New record version created; the previous version was preserved.');
    if (result) await loadBundle(session, patientId);
    return Boolean(result);
  }

  async function createQr(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!session) return;
    setQrResult(null);
    await run(() => api.issueQr(session.token, patientId, qrScopes), value => {
      setQrGrant(value);
      void api.qrCredentials(session.token, patientId).then(result => setQrCredentials(result.items)).catch(() => undefined);
    }, 'Short-lived, single-use QR credential created.');
  }

  async function validateScannedQr(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const token = tokenFromValue(qrInput);
    if (!token) { setBanner({ kind: 'error', text: 'Enter a QR URL or opaque token first.' }); return; }
    await run(() => api.validateQr(session?.token, token), value => {
      setQrResult(value);
      setQrInput('');
    }, 'QR access validated. Patient profile and records are displayed below.');
  }

  async function selectLedger(kind: 'medical' | 'audit') {
    if (!session) return;
    setLedgerKind(kind);
    await run(() => api.ledger(session.token, patientId, kind), value => setLedgerRows(value.items), `${kind === 'medical' ? 'Medical' : 'Audit'} ledger loaded.`);
  }

  async function verifyPatient() {
    if (!session) return;
    await run(() => api.verify(session.token, patientId), setVerification, 'Verification completed. Read the status and issue details below.');
  }

  async function loadAccessHistory() {
    if (!session) return;
    await run(() => api.accessHistory(session.token, patientId), value => setHistoryRows(value.items), 'Patient access history loaded.');
  }

  async function loadCheckpoints() {
    if (!session) return;
    await run(() => api.checkpoints(session.token, patientId), value => setCheckpointRows(value.items), 'Signed checkpoint history loaded.');
  }

  async function submitImport(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!session || !migrationText.trim()) return;
    await run(() => api.import(session.token, migrationFormat, migrationFile || 'synthetic-demo-source', migrationText), setMigrationResult, 'Import report received. Review imported, duplicate, and rejected rows.');
  }

  async function runTamper(reset: boolean) {
    if (!session) return;
    const result = await run(() => api.tamper(session.token, patientId, tamperRecord, reset), value => {
      setTamperVerification(value.verification);
      setTamperActive(!reset && value.tampered === true);
    }, reset ? 'Synthetic record restored. Verification should return to VALID.' : 'Synthetic record altered. Verification should detect the mismatch.');
    if (result?.verification) setVerification(result.verification);
  }

  async function revokeQr() {
    if (!session || !qrGrant) return;
    const result = await run(() => api.revokeQr(session.token, patientId, qrGrant.token_id), () => {
      setQrGrant(null);
      void api.qrCredentials(session.token, patientId).then(value => setQrCredentials(value.items)).catch(() => undefined);
    }, 'QR credential revoked.');
    if (result && !result.revoked) setBanner({ kind: 'info', text: 'The credential was already inactive.' });
  }

  async function revokeListedQr(tokenId: string) {
    if (!session) return;
    await run(() => api.revokeQr(session.token, patientId, tokenId), () => {
      void api.qrCredentials(session.token, patientId).then(value => setQrCredentials(value.items)).catch(() => undefined);
    }, 'QR credential revoked.');
  }

  function logout() {
    scannerRef.current?.stop();
    setScanning(false);
    setSession(null);
    setBundle(null);
    setPatients([]);
    setLedgerRows([]);
    setHistoryRows([]);
    setCheckpointRows([]);
    setQrGrant(null);
    setQrResult(null);
    setQrInput('');
    setQrCredentials([]);
    setPage('overview');
    setBanner({ kind: 'info', text: 'Signed out. The in-memory session was cleared.' });
  }

  const name = bundle?.patient.display_name || session?.user.username || 'Demo user';

  if (publicQrAccess) return <PublicQrPage access={publicQrAccess} />;

  if (!session) return (
    <main className="auth-shell">
      <header className="topbar"><a className="brand" href="/"><span className="brand-mark">M</span> medchain</a><span className="demo-label"><i className="demo-dot" /> Synthetic demo</span></header>
      <section className="auth-layout">
        <div className="auth-intro"><p className="eyebrow">LOCAL EDUCATIONAL SIMULATION</p><h1>Health records,<br />with integrity in view.</h1><p>Explore fictional patient timelines, role-based access, independent ledgers and signed verification.</p><div className={`connection connection--${health}`}><i className="connection-dot" />API {health === 'online' ? 'reachable' : health === 'offline' ? 'unavailable' : 'checking'}<span>·</span><code>/health/ready</code></div></div>
        <form className="panel login-panel" onSubmit={signIn}>
          <div className="panel-kicker">DEMO ACCESS</div><h2>Sign in</h2><p className="muted">Use a local demo account configured in the ignored <code>.env</code> file.</p>
          <label>Demo username<input autoComplete="username" value={username} onChange={event => setUsername(event.target.value)} required /></label>
          <label>Password<input type="password" autoComplete="current-password" value={password} onChange={event => setPassword(event.target.value)} required /></label>
          <button className="button button-primary button-wide" disabled={busy || health !== 'online'}>{busy ? 'Signing in…' : 'Sign in securely'}</button>
          <p className="privacy-note">Demo only. Never enter real patient information. The session token is held in memory and cleared when you sign out.</p>
        </form>
      </section>
      {banner && <BannerView banner={banner} />}
      <footer className="footer"><span>MedChain / Synthetic records only</span><span>Not for clinical use</span></footer>
    </main>
  );

  return (
    <main className="app-shell">
      <header className="topbar app-topbar"><a className="brand" href="/" aria-label="MedChain home"><span className="brand-mark">M</span> medchain</a><div className="topbar-right"><span className="demo-label"><i className="demo-dot" /> Synthetic demo</span><span className="signed-in"><b>{session.user.role.replace('_', ' ')}</b> · {name}</span><button className="button button-quiet" onClick={logout}>Sign out</button></div></header>
      <div className="app-layout">
        <aside className="sidebar"><div className="side-label">WORKSPACE</div><nav aria-label="Main navigation">{visibleNavigation.map(item => <button key={item.id} className={`nav-item ${page === item.id ? 'is-active' : ''}`} onClick={() => { if (item.id !== 'qr') { setScanning(false); scannerRef.current?.stop(); } setPage(item.id); setBanner(null); if (item.id === 'patients') void loadDirectory(); }}><span className="nav-glyph">{item.label.slice(0, 1)}</span>{item.label}</button>)}</nav><div className="sidebar-note"><strong>Simulation mode</strong><span>Patient and medical details here are fictional.</span></div></aside>
        <section className="main-content">
          {banner && <BannerView banner={banner} />}
          {page === 'overview' && <OverviewPage session={session} patients={patients} datasetCounts={datasetCounts} bundle={bundle} busy={busy} onSeed={() => void run(() => api.seed(session.token), value => { setDatasetCounts(value); void loadDirectory(); }, value => `Seeded ${value.patients} synthetic patients and ${value.records} records.`)} onDirectory={() => { setPage('patients'); void loadDirectory(); }} onOpenRecords={() => setPage('records')} onOpenQr={() => setPage('qr')} />}
          {page === 'patients' && <PatientsPage patients={patients} busy={busy} selectedId={patientId} canCreate={['doctor', 'hospital_admin'].includes(session.user.role)} onCreate={createPatient} onLoad={() => void loadDirectory()} onSelect={id => { void choosePatient(id); setPage('records'); }} />}
          {page === 'patients-import' && <PatientImportPage format={patientImportFormat} setFormat={value => { setPatientImportFormat(value); setPatientImportPreviewed(false); setPatientImportReport(null); setPatientImportKey(crypto.randomUUID()); }} content={patientImportContent} setContent={value => { setPatientImportContent(value); setPatientImportPreviewed(false); setPatientImportReport(null); setPatientImportKey(crypto.randomUUID()); }} source={patientImportSource} setSource={setPatientImportSource} report={patientImportReport} previewed={patientImportPreviewed} busy={busy} onPreview={() => void previewPatientBatch()} onImport={() => void importPatientBatch()} />}
          {page === 'records' && <RecordsPage session={session} patientId={patientId} bundle={bundle} verification={verification} busy={busy} onPatientId={setPatientId} onLoad={() => session && void loadBundle(session, patientId)} onVerify={() => void verifyPatient()} onCreateRecord={createPatientRecord} onAmendRecord={amendPatientRecord} onUpdatePatient={updatePatient} onPatientVersions={id => api.patientVersions(session.token, id)} />}
          {page === 'qr' && <QrPage session={session} patientId={patientId} scopes={qrScopes} grant={qrGrant} credentials={qrCredentials} image={qrImage} input={qrInput} setInput={setQrInput} result={qrResult} scanning={scanning} videoRef={videoRef} busy={busy} onPatientId={setPatientId} onIssue={createQr} onValidate={validateScannedQr} onScan={() => setScanning(value => !value)} onClear={() => { setQrGrant(null); setQrResult(null); setQrInput(''); }} onRevoke={() => void revokeQr()} onRevokeCredential={id => void revokeListedQr(id)} />}
          {page === 'ledgers' && <LedgerPage patientId={patientId} setPatientId={setPatientId} kind={ledgerKind} rows={ledgerRows} history={historyRows} checkpoints={checkpointRows} busy={busy} onLoad={() => void selectLedger(ledgerKind)} onKind={kind => { setLedgerKind(kind); void selectLedger(kind); }} onHistory={() => void loadAccessHistory()} onCheckpoints={() => void loadCheckpoints()} />}
          {page === 'migration' && <MigrationPage format={migrationFormat} setFormat={setMigrationFormat} text={migrationText} setText={setMigrationText} fileName={migrationFile} setFileName={setMigrationFile} result={migrationResult} busy={busy} onSubmit={submitImport} />}
          {page === 'integrity' && <IntegrityPage patientId={patientId} setPatientId={setPatientId} recordId={tamperRecord} setRecordId={setTamperRecord} active={tamperActive} verification={tamperVerification} busy={busy} onTamper={() => void runTamper(false)} onReset={() => void runTamper(true)} />}
        </section>
      </div>
      <footer className="app-footer"><span>MedChain <i>/</i> Synthetic-data demo</span><span>Local simulation · Not for clinical use</span></footer>
    </main>
  );
}

function BannerView({ banner }: { banner: NonNullable<Banner> }) {
  return <div className={`banner banner-${banner.kind}`} role="status"><span aria-hidden="true">{banner.kind === 'success' ? '✓' : banner.kind === 'error' ? '!' : 'i'}</span>{banner.text}</div>;
}

function PageTitle({ eyebrow, title, detail, action }: { eyebrow: string; title: string; detail: string; action?: ReactNode }) {
  return <div className="page-title"><div><p className="eyebrow">{eyebrow}</p><h1>{title}</h1><p className="page-detail">{detail}</p></div>{action}</div>;
}

function OverviewPage({ session, patients, datasetCounts, bundle, busy, onSeed, onDirectory, onOpenRecords, onOpenQr }: { session: Session; patients: Patient[]; datasetCounts: { patients: number; records: number } | null; bundle: PatientBundle | null; busy: boolean; onSeed: () => void; onDirectory: () => void; onOpenRecords: () => void; onOpenQr: () => void }) {
  const admin = session.user.role === 'hospital_admin';
  const canBrowse = ['doctor', 'hospital_admin'].includes(session.user.role);
  return <>
    <PageTitle eyebrow="DEMO CONTROL ROOM" title={`Welcome, ${session.user.username}`} detail="A synthetic-data workspace for patient access, audit trails and record integrity." action={<span className="status-pill status-live"><i />{busy ? 'Working' : 'API connected'}</span>} />
    <div className="summary-grid"><article className="summary-card"><span className="summary-label">PATIENT DATA</span><strong>{datasetCounts?.patients ?? (patients.length || (bundle ? 1 : '—'))}</strong><span>{patients.length ? 'synthetic profiles loaded' : 'seed or load the demo set'}</span></article><article className="summary-card"><span className="summary-label">{datasetCounts ? 'SEED RECORDS' : 'RECORDS IN VIEW'}</span><strong>{datasetCounts?.records ?? (bundle ? bundle.records.length : '—')}</strong><span>{datasetCounts ? 'base items from the fictional dataset' : 'loaded for the selected patient'}</span></article><article className="summary-card"><span className="summary-label">YOUR ROLE</span><strong className="role-value">{session.user.role.replace('_', ' ')}</strong><span>permissions are enforced by the API</span></article><article className="summary-card"><span className="summary-label">INTEGRITY</span><strong className={`status-value status-${bundle?.verification.status.toLowerCase() || 'idle'}`}>{bundle?.verification.status || 'Not checked'}</strong><span>retrieval and verification are separate</span></article></div>
    <div className="content-grid"><section className="panel journey-panel"><div className="panel-heading"><div><div className="panel-kicker">START HERE</div><h2>Demo workflow</h2></div><span className="subtle-tag">4 steps</span></div><ol className="journey-list"><li><span className="step-number">01</span><div><strong>{admin ? 'Seed synthetic patients' : session.user.role === 'patient' ? 'Open your patient timeline' : 'Browse synthetic patients'}</strong><p>{admin ? 'Create the eight fictional profiles, records, ledgers and checkpoints.' : session.user.role === 'patient' ? 'Review your assigned synthetic profile and chronological records.' : 'Open the directory to select a patient record.'}</p>{admin ? <button className="button button-primary" disabled={busy} onClick={onSeed}>Initialize demo dataset</button> : <button className="button button-primary" onClick={() => canBrowse ? onDirectory() : onOpenRecords()}>{canBrowse ? 'Open patient directory' : 'Open my records'}</button>}</div></li><li><span className="step-number">02</span><div><strong>Open patient records</strong><p>Doctors and admins can open any synthetic patient record. Patients can open their own.</p><button className="button button-secondary" onClick={() => canBrowse ? onDirectory() : onOpenRecords()}>Open records</button></div></li><li><span className="step-number">03</span><div><strong>Issue or scan a QR credential</strong><p>Scan the short-lived QR link to open the patient's profile and records. Anyone holding it can use it once.</p><button className="button button-secondary" onClick={onOpenQr}>Open QR access</button></div></li><li><span className="step-number">04</span><div><strong>Inspect integrity and audit</strong><p>Explore both ledgers, verify signed history, or run the reversible demo tamper.</p><button className="button button-secondary" onClick={() => canBrowse ? onDirectory() : onOpenRecords()}>{canBrowse ? 'Open patient directory' : 'Review timeline'}</button></div></li></ol></section><aside className="panel guardrail-panel"><div className="panel-kicker">DEMO SAFEGUARDS</div><h2>Built for a controlled walkthrough</h2><ul className="check-list"><li><span>✓</span>Only seeded fictional records</li><li><span>✓</span>Role and patient ownership are checked by the API</li><li><span>✓</span>QR tokens are opaque and expire</li><li><span>✓</span>Record retrieval does not imply integrity</li></ul><div className="notice-inline">Never use real patient information. MedChain is not for clinical use.</div></aside></div>
  </>;
}

function PatientsPage({ patients, busy, selectedId, canCreate, onCreate, onLoad, onSelect }: { patients: Patient[]; busy: boolean; selectedId: string; canCreate: boolean; onCreate: (input: PatientInput) => Promise<boolean>; onLoad: () => void; onSelect: (id: string) => void }) {
  return <><PageTitle eyebrow="PATIENT DIRECTORY" title="Patient directory" detail="Create a fictional patient, then open the profile to add records and issue a QR." action={<button className="button button-secondary" onClick={onLoad} disabled={busy}>Refresh directory</button>} />
    {canCreate && <PatientCreateForm busy={busy} onCreate={onCreate} />}
    {patients.length === 0 ? <EmptyState title="No directory loaded" detail="Initialize the fictional patient set from Overview, or create a patient using the form above." /> : <section className="panel table-panel"><div className="table-head"><span>Patient</span><span>Patient ID</span><span /></div>{patients.map(patient => <div className={`table-row ${selectedId === patient.patient_id ? 'row-selected' : ''}`} key={patient.patient_id}><div className="patient-cell"><span className="avatar">{patient.display_name.slice(0, 1)}</span><div><strong>{patient.display_name}</strong></div></div><code>{patient.patient_id}</code><button className="text-button" onClick={() => onSelect(patient.patient_id)}>Open patient record →</button></div>)}</section>}</>;
}

function PatientCreateForm({ busy, onCreate }: { busy: boolean; onCreate: (input: PatientInput) => Promise<boolean> }) {
  const [patientId, setPatientId] = useState('');
  const [displayName, setDisplayName] = useState('');
  const [dateOfBirth, setDateOfBirth] = useState('');
  const [conditions, setConditions] = useState('');
  const [allergies, setAllergies] = useState('');
  const [fictional, setFictional] = useState(true);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const saved = await onCreate({ patient_id: patientId.trim() || undefined, display_name: displayName.trim(),
      date_of_birth: dateOfBirth || undefined, conditions: splitList(conditions), allergies: splitList(allergies), synthetic: true });
    if (saved) { setPatientId(''); setDisplayName(''); setDateOfBirth(''); setConditions(''); setAllergies(''); }
  }
  return <form className="panel stack-form patient-create" onSubmit={submit}><div className="panel-heading"><div><div className="panel-kicker">CREATE PATIENT</div><h2>New fictional profile</h2></div><span className="subtle-tag">Encrypted before storage</span></div>
    <div className="form-columns"><label>Patient ID <span className="form-hint">Leave blank to generate</span><input value={patientId} onChange={event => setPatientId(event.target.value)} maxLength={64} placeholder="PAT-1042" /></label><label>Full name<input value={displayName} onChange={event => setDisplayName(event.target.value)} maxLength={120} placeholder="Aarav Mehta" required /></label><label>Date of birth<input type="date" value={dateOfBirth} onChange={event => setDateOfBirth(event.target.value)} /></label><label>Conditions <span className="form-hint">Separate multiple entries with semicolons</span><input value={conditions} onChange={event => setConditions(event.target.value)} placeholder="Fictional follow-up" /></label><label>Allergies <span className="form-hint">Separate multiple entries with semicolons</span><input value={allergies} onChange={event => setAllergies(event.target.value)} placeholder="None recorded" /></label></div>
    <label className="synthetic-confirm"><input type="checkbox" checked={fictional} onChange={event => setFictional(event.target.checked)} required /><span>All details are fictional and created only for this demonstration.</span></label><div className="button-row"><button className="button button-primary" disabled={busy || !fictional || !displayName.trim()}>{busy ? 'Creating…' : 'Create patient profile'}</button></div>
  </form>;
}

function splitList(value: string) { return value.split(';').map(item => item.trim()).filter(Boolean); }

function PatientImportPage({ format, setFormat, content, setContent, source, setSource, report, previewed, busy, onPreview, onImport }: { format: 'csv' | 'json'; setFormat: (value: 'csv' | 'json') => void; content: string; setContent: (value: string) => void; source: string; setSource: (value: string) => void; report: PatientImportReport | null; previewed: boolean; busy: boolean; onPreview: () => void; onImport: () => void }) {
  return <><PageTitle eyebrow="BULK PATIENT INTAKE" title="Import patient profiles" detail="Preview a synthetic CSV or JSON file. Each accepted patient is encrypted and receives signed registration and audit events." /><div className="content-grid migration-grid"><section className="panel stack-form"><div className="panel-kicker">IMPORT FILE</div><label>Format<select value={format} onChange={event => setFormat(event.target.value as 'csv' | 'json')}><option value="csv">CSV</option><option value="json">JSON</option></select></label><label>Source name<input value={source} onChange={event => setSource(event.target.value)} maxLength={120} required /></label><label>Choose a file<input type="file" accept={format === 'csv' ? '.csv,text/csv' : '.json,application/json'} onChange={event => { const file = event.target.files?.[0]; if (file) void file.text().then(setContent); }} /></label><label>Or paste rows<textarea className="code-textarea" rows={12} value={content} onChange={event => setContent(event.target.value)} placeholder={format === 'csv' ? 'patient_id,display_name,date_of_birth,conditions,allergies\nPAT-1042,Aarav Mehta,1990-04-12,fictional follow-up,None recorded' : '[{"patient_id":"PAT-1042","display_name":"Aarav Mehta","conditions":["fictional follow-up"]}]'} /></label><div className="synthetic-confirm"><span>✓</span><div><b>Fictional data only</b><small>Only rows marked synthetic can be accepted.</small></div></div><div className="button-row"><button className="button button-secondary" disabled={busy || !content.trim()} onClick={onPreview}>Preview rows</button><button className="button button-primary" onClick={onImport} disabled={busy || !previewed || !report?.accepted}>{busy ? 'Working…' : 'Import accepted patients'}</button></div></section><section className="panel"><div className="panel-kicker">VALIDATION REPORT</div><h2>{report ? 'Rows reviewed' : 'No preview yet'}</h2>{report ? <><div className="import-stats"><div><b>{report.accepted ?? report.imported ?? 0}</b><small>{previewed ? 'Ready' : 'Imported'}</small></div><div><b>{report.duplicates ?? 0}</b><small>Duplicates</small></div><div><b>{report.rejected ?? 0}</b><small>Rejected</small></div></div><div className="import-row-list">{report.rows.map(row => <div className="import-row" key={`${row.row}-${row.patient_id || 'unknown'}`}><span>Row {row.row}</span><code>{row.patient_id || 'ID missing'}</code><strong className={`import-${row.status}`}>{row.status}</strong>{row.error && <small>{row.error}</small>}</div>)}</div></> : <EmptyState title="Preview before import" detail="The report identifies valid rows, repeated IDs, and missing fields before any profile is written." />}</section></div></>;
}

function PatientProfileEditor({ patient, busy, onCancel, onSave }: { patient: Patient; busy: boolean; onCancel: () => void; onSave: (value: PatientUpdateInput) => Promise<boolean> }) {
  const [displayName, setDisplayName] = useState(patient.display_name);
  const [dateOfBirth, setDateOfBirth] = useState(patient.date_of_birth || '');
  const [conditions, setConditions] = useState(patient.conditions?.join('; ') || '');
  const [allergies, setAllergies] = useState(patient.allergies?.join('; ') || '');
  const [provider, setProvider] = useState(patient.provider_id || '');
  const [organization, setOrganization] = useState(patient.organization_id || '');
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (await onSave({ display_name: displayName.trim(), date_of_birth: dateOfBirth || undefined,
      conditions: splitList(conditions), allergies: splitList(allergies), provider_id: provider || undefined,
      organization_id: organization || undefined })) onCancel();
  }
  return <form className="panel stack-form patient-create" onSubmit={submit}><div className="panel-kicker">NEW PROFILE VERSION</div><h2>Edit patient details</h2><label>Full name<input value={displayName} onChange={event => setDisplayName(event.target.value)} maxLength={120} required /></label><div className="form-columns"><label>Date of birth<input type="date" value={dateOfBirth} onChange={event => setDateOfBirth(event.target.value)} /></label><label>Provider<input value={provider} onChange={event => setProvider(event.target.value)} maxLength={80} /></label><label>Organization<input value={organization} onChange={event => setOrganization(event.target.value)} maxLength={80} /></label><label>Conditions<input value={conditions} onChange={event => setConditions(event.target.value)} /></label><label>Allergies<input value={allergies} onChange={event => setAllergies(event.target.value)} /></label></div><div className="button-row"><button className="button button-primary" disabled={busy}>{busy ? 'Saving…' : 'Save new profile version'}</button><button className="button button-secondary" type="button" onClick={onCancel}>Cancel</button></div></form>;
}

function RecordsPage({ session, patientId, bundle, verification, busy, onPatientId, onLoad, onVerify, onCreateRecord, onAmendRecord, onUpdatePatient, onPatientVersions }: { session: Session; patientId: string; bundle: PatientBundle | null; verification: Verification | null; busy: boolean; onPatientId: (value: string) => void; onLoad: () => void; onVerify: () => void; onCreateRecord: (input: SyntheticRecordInput) => Promise<boolean>; onAmendRecord: (recordId: string, input: SyntheticRecordInput) => Promise<boolean>; onUpdatePatient: (input: PatientUpdateInput) => Promise<boolean>; onPatientVersions: (patientId: string) => Promise<{ items: { version: number; created_at: string; actor_id?: string; supersedes_version?: number; profile: Patient }[] }> }) {
  const patient = session.user.role === 'patient';
  const doctor = ['doctor', 'hospital_admin'].includes(session.user.role);
  const [amending, setAmending] = useState<MedicalRecord | null>(null);
  const [editingProfile, setEditingProfile] = useState(false);
  const [profileVersions, setProfileVersions] = useState<{ version: number; created_at: string; actor_id?: string; supersedes_version?: number; profile: Patient }[]>([]);
  const [showProfileHistory, setShowProfileHistory] = useState(false);
  return <><PageTitle eyebrow="PATIENT WORKSPACE" title={bundle?.patient.display_name || 'Patient records'} detail="Review the profile and chronological timeline. Integrity verification is an independent action." action={!patient && <div className="patient-lookup"><input aria-label="Patient ID" value={patientId} onChange={event => onPatientId(event.target.value)} /><button className="button button-primary" onClick={onLoad} disabled={busy}>Load records</button></div>} />
    {!bundle ? <EmptyState title="Patient details are not loaded" detail="Doctors and admins can enter any patient ID. Patient accounts can access their own profile only." /> : <>
      <div className="profile-grid"><section className="panel profile-card"><div className="profile-heading"><span className="avatar avatar-large">{bundle.patient.display_name.slice(0, 1)}</span><div><div className="panel-kicker">SYNTHETIC PATIENT · PROFILE V{bundle.patient.profile_version || 1}</div><h2>{bundle.patient.display_name}</h2><code>{bundle.patient.patient_id}</code></div></div><div className="profile-facts"><div><small>DATE OF BIRTH</small><strong>{bundle.patient.date_of_birth || '—'}</strong></div><div><small>PROVIDER</small><strong>{bundle.patient.provider_id || '—'}</strong></div><div><small>ORGANIZATION</small><strong>{bundle.patient.organization_id || '—'}</strong></div></div>{bundle.patient.conditions?.length ? <p className="muted"><b>Conditions:</b> {bundle.patient.conditions.join(' · ')}</p> : null}{bundle.patient.allergies?.length ? <p className="muted"><b>Allergies:</b> {bundle.patient.allergies.join(' · ')}</p> : null}{bundle.patient.status && <p className="muted"><b>Status:</b> {bundle.patient.status}</p>}{doctor && <div className="button-row"><button className="button button-secondary" onClick={() => setEditingProfile(value => !value)}>{editingProfile ? 'Close profile editor' : 'Edit patient profile'}</button><button className="button button-quiet" onClick={() => { setShowProfileHistory(value => !value); void onPatientVersions(bundle.patient.patient_id).then(value => setProfileVersions(value.items)); }}>Profile history</button></div>}</section><VerificationCard verification={verification || bundle.verification} /></div>
      {doctor && editingProfile && <PatientProfileEditor patient={bundle.patient} busy={busy} onCancel={() => setEditingProfile(false)} onSave={async value => { const saved = await onUpdatePatient(value); if (saved) setEditingProfile(false); return saved; }} />}
      {doctor && showProfileHistory && <section className="panel profile-history"><div className="panel-kicker">IMMUTABLE PROFILE HISTORY</div><h2>Previous profile versions</h2>{profileVersions.length ? profileVersions.map(item => <div className="import-row" key={item.version}><b>Version {item.version}</b><span>{displayDate(item.created_at)}</span><span>{item.actor_id || 'system'}</span><span>{item.profile.display_name}</span></div>) : <p className="muted">No profile history has been loaded.</p>}</section>}
      <section className="panel timeline-panel"><div className="panel-heading"><div><div className="panel-kicker">RECORD RETRIEVAL</div><h2>Chronological timeline</h2></div><div className="button-row"><span className="subtle-tag">{bundle.records.length} synthetic records</span><button className="button button-secondary" onClick={onVerify} disabled={busy}>Run verification</button></div></div>{bundle.timeline.map((record, index) => { const successor = bundle.records.find(item => item.supersedes_record_id === record.record_id); return <RecordCard key={record.record_id} record={record} index={index} supersededBy={successor?.record_id} canAmend={doctor && !successor} onAmend={() => setAmending(record)} />; })}</section>
      {doctor && (amending ? <RecordEditor key={amending.record_id} record={amending} busy={busy} onCancel={() => setAmending(null)} onSave={input => onAmendRecord(amending.record_id, input)} /> : <RecordEditor busy={busy} onCancel={() => undefined} onSave={onCreateRecord} />)}
      {patient && <div className="notice-inline">You can view your own synthetic records. Doctors and admins can view all patient records after signing in. Access is recorded in the audit ledger.</div>}
    </>}
  </>;
}

function RecordCard({ record, index, supersededBy, canAmend, onAmend }: { record: MedicalRecord; index: number; supersededBy?: string; canAmend: boolean; onAmend: () => void }) {
  return <article className="timeline-row"><div className="timeline-marker"><span>{String(index + 1).padStart(2, '0')}</span><i /></div><div className="record-card"><div className="record-topline"><span className="record-type">{record.record_type.replace('_', ' ')}{record.version ? ` · v${record.version}` : ''}</span><time>{displayDate(record.occurred_at)}</time></div><h3>{record.summary}</h3>{record.payload?.notes != null && <p className="muted">{String(record.payload.notes)}</p>}<div className="record-meta"><code>{record.record_id}</code><span>{record.provider_id || 'Synthetic provider'}</span><span>{record.supersedes_record_id ? `Amends ${record.supersedes_record_id}` : supersededBy ? `Superseded by ${supersededBy}` : 'Original record'}</span></div>{canAmend && <button className="text-button" onClick={onAmend}>Create amended version</button>}</div></article>;
}

function RecordEditor({ record, busy, onCancel, onSave }: { record?: MedicalRecord; busy: boolean; onCancel: () => void; onSave: (input: SyntheticRecordInput) => Promise<boolean> }) {
  const [recordType, setRecordType] = useState<SyntheticRecordInput['record_type']>((record?.record_type as SyntheticRecordInput['record_type']) || 'consultation');
  const [occurredAt, setOccurredAt] = useState(() => localDateTime(record?.occurred_at));
  const [summary, setSummary] = useState(record?.summary || '');
  const [notes, setNotes] = useState(String(record?.payload?.notes || ''));
  const [fictional, setFictional] = useState(true);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const saved = await onSave({ synthetic: true, record_type: recordType, occurred_at: new Date(occurredAt).toISOString(), summary, notes });
    if (saved) onCancel();
  }
  return <section className="panel record-editor"><div className="panel-kicker">{record ? `AMEND ${record.record_id}` : 'NEW SYNTHETIC RECORD'}</div><h2>{record ? `Create version ${(record.version || 1) + 1}` : 'Create a record'}</h2>{record && <p className="muted">The original stays in history. This creates a linked version and ledger amendment.</p>}<form className="stack-form" onSubmit={submit}><label>Record type<select value={recordType} onChange={event => setRecordType(event.target.value as SyntheticRecordInput['record_type'])}><option value="consultation">Consultation</option><option value="diagnosis">Diagnosis</option><option value="lab_report">Lab report</option><option value="prescription">Prescription</option><option value="history">History</option></select></label><label>Date and time<input type="datetime-local" value={occurredAt} onChange={event => setOccurredAt(event.target.value)} required /></label><label>Summary<input value={summary} onChange={event => setSummary(event.target.value)} maxLength={500} required /></label><label>Fictional notes<textarea value={notes} onChange={event => setNotes(event.target.value)} maxLength={2000} rows={3} /></label><label className="synthetic-confirm"><input type="checkbox" checked={fictional} onChange={event => setFictional(event.target.checked)} required /><span>These details are fictional demo data only.</span></label><div className="button-row"><button className="button button-primary" disabled={busy || !fictional}>{busy ? 'Saving…' : record ? 'Save amended version' : 'Create record'}</button>{record && <button className="button button-secondary" type="button" onClick={onCancel}>Cancel</button>}</div></form></section>;
}

function localDateTime(value?: string) {
  const date = value ? new Date(value) : new Date();
  date.setMinutes(date.getMinutes() - date.getTimezoneOffset());
  return date.toISOString().slice(0, 16);
}

function VerificationCard({ verification }: { verification: Verification }) {
  const tone = verification.status.toLowerCase();
  return <section className="panel verification-card"><div className="panel-kicker">CRYPTOGRAPHIC CHECK</div><div className="verification-status"><span className={`verification-icon status-${tone}`}>{verification.status === 'VALID' ? '✓' : verification.status === 'INVALID' ? '!' : '?'}</span><div><small>INTEGRITY STATUS</small><strong className={`status-${tone}`}>{verification.status}</strong></div></div><p className="muted">{verification.checked_blocks} blocks · {verification.checked_records ?? 0} records checked</p>{verification.issues?.map((issue, index) => <div className="issue-row" key={`${issue.category}-${index}`}><b>{issue.category}</b><span>{issue.message}</span>{issue.ledger_type && <code>{issue.ledger_type}{issue.index !== undefined ? ` #${issue.index}` : ''}</code>}</div>)}</section>;
}

function QrPage({ session, patientId, scopes: selected, grant, credentials, image, input, setInput, result, scanning, videoRef, busy, onPatientId, onIssue, onValidate, onScan, onClear, onRevoke, onRevokeCredential }: { session: Session; patientId: string; scopes: string[]; grant: QrGrant | null; credentials: StoredQr[]; image: string; input: string; setInput: (value: string) => void; result: QrResult | null; scanning: boolean; videoRef: RefObject<HTMLVideoElement | null>; busy: boolean; onPatientId: (value: string) => void; onIssue: (event: FormEvent<HTMLFormElement>) => void; onValidate: (event: FormEvent<HTMLFormElement>) => void; onScan: () => void; onClear: () => void; onRevoke: () => void; onRevokeCredential: (id: string) => void }) {
  const canIssue = ['patient', 'doctor', 'hospital_admin'].includes(session.user.role);
  return <><PageTitle eyebrow="SCOPED QR ACCESS" title="QR access" detail="The token grants read access only to the patient profile and records listed here." />
    <div className="content-grid"><section className="panel"><div className="panel-kicker">ISSUE A CREDENTIAL</div><h2>Generate a short-lived QR</h2><p className="muted">One use · 15 minute expiry. Signed-in doctors, admins, or the patient can issue it. Scanning the QR opens the record directly.</p><form className="stack-form" onSubmit={onIssue}><label>Patient ID<input value={patientId} onChange={event => onPatientId(event.target.value)} required /></label><div className="notice-inline">This QR grants read access to the patient profile and all patient records.</div><button className="button button-primary" disabled={!canIssue || busy || selected.length < 2}>{busy ? 'Creating…' : 'Create QR credential'}</button>{!canIssue && <p className="form-hint">Sign in with a patient, doctor or admin account to issue a QR.</p>}</form>{grant && <div className="qr-issued"><div className="panel-kicker">TOKEN SHOWN ONCE</div>{image && <img className="qr-image" src={image} alt="Opaque QR access credential" />}<code className="token-preview">{grant.token.slice(0, 12)}…</code><p className="muted">Expires {displayDate(grant.expires_at)} · {grant.max_uses} use</p><p className="privacy-note">Anyone with this QR can read the profile and records until it is used, expires, or is revoked. Keep the QR private.</p><div className="button-row"><button className="button button-quiet" onClick={onClear}>Clear QR from this screen</button>{session.user.role === 'patient' && <button className="button button-danger" onClick={onRevoke}>Revoke credential</button>}</div></div>}{credentials.length > 0 && <div className="credential-list"><div className="panel-kicker">CREDENTIAL HISTORY</div>{credentials.map(item => { const active = !item.revoked_at && new Date(item.expires_at).getTime() > Date.now() && item.uses < item.max_uses; return <div className="credential-row" key={item.token_id}><span><b>{active ? 'Active' : item.revoked_at ? 'Revoked' : 'Expired / used'}</b><small>{item.scopes.join(', ')} · expires {displayDate(item.expires_at)}</small></span>{active && session.user.role === 'patient' && <button className="text-button danger-text" onClick={() => onRevokeCredential(item.token_id)}>Revoke</button>}</div>; })}</div>}</section>
      <section className="panel"><div className="panel-kicker">SCAN OR VALIDATE</div><h2>Use a QR credential</h2><p className="muted">Scan with this device’s camera or paste the access URL. Opening a QR link in any camera app validates its token and displays the permitted demo profile and records.</p><form className="stack-form" onSubmit={onValidate}><label>QR URL or opaque token<textarea rows={3} value={input} onChange={event => setInput(event.target.value)} placeholder="Paste a QR access URL or token" /></label><div className="button-row"><button className="button button-secondary" type="button" onClick={onScan}>{scanning ? 'Stop camera' : 'Use camera'}</button><button className="button button-primary" disabled={busy || !input.trim()}>Validate access</button></div></form>{scanning && <div className="scanner-frame"><video ref={videoRef} muted playsInline /><p>Point the camera at a MedChain QR code.</p></div>}{result && <QrAccessResult result={result} />}</section></div>
    <div className="notice-inline qr-note">A QR scanned on another device needs a reachable app address and API address. Set <code>MEDCHAIN_PUBLIC_BASE_URL</code> and <code>VITE_API_BASE_URL</code> to deployed HTTPS URLs; this local simulation cannot make a <code>localhost</code> link reachable from a phone.</div>
    </>;
}

function PublicQrPage({ access }: { access: PublicQrAccess }) {
  return <main className="auth-shell"><header className="topbar"><a className="brand" href="/"><span className="brand-mark">M</span> medchain</a><span className="demo-label"><i className="demo-dot" /> Synthetic demo</span></header><section className="qr-public"><p className="eyebrow">ONE-USE QR ACCESS</p><h1>Patient record</h1><p className="muted">Anyone with this active QR can read the profile and records without signing in. UI-issued tokens work once, expire in 15 minutes, and can be revoked. QR possession does not identify the scanner.</p>{access.state === 'loading' && <section className="panel"><p className="muted">Validating the QR token…</p></section>}{access.state === 'error' && <section className="panel"><div className="panel-kicker">ACCESS UNAVAILABLE</div><p className="muted">{access.message}</p></section>}{access.state === 'loaded' && <QrAccessResult result={access.result} />}<div className="notice-inline qr-note">Educational simulation only. Do not enter or share real patient information.</div></section><footer className="footer"><span>MedChain / Synthetic records only</span><span>Not for clinical use</span></footer></main>;
}

function QrAccessResult({ result }: { result: QrResult }) {
  return <div className="qr-result"><div className="result-heading"><span className="status-pill status-synthetic">Access allowed</span><code>{result.patient_id}</code></div>{result.patient && <h3>{result.patient.display_name}</h3>}{result.patient && <div className="profile-facts"><div><small>DATE OF BIRTH</small><strong>{result.patient.date_of_birth || '—'}</strong></div><div><small>CONDITIONS</small><strong>{result.patient.conditions?.join(', ') || '—'}</strong></div><div><small>ALLERGIES</small><strong>{result.patient.allergies?.join(', ') || '—'}</strong></div><div><small>PROVIDER</small><strong>{result.patient.provider_id || '—'}</strong></div><div><small>ORGANIZATION</small><strong>{result.patient.organization_id || '—'}</strong></div><div><small>STATUS</small><strong>{result.patient.status || '—'}</strong></div></div>}{result.records?.map(record => <div className="mini-record" key={record.record_id}><b>{record.record_type.replace('_', ' ')} · {displayDate(record.occurred_at)}</b><span>{record.summary}</span><span>{String(record.payload?.notes || '')}</span><small>{record.record_id} · {record.provider_id || 'Synthetic provider'} · {record.organization_id || ''} · version {record.version ?? 1} · {record.status || ''}</small></div>)}{result.verification && <VerificationCard verification={result.verification} />}</div>;
}

function LedgerPage({ patientId, setPatientId, kind, rows, history, checkpoints, busy, onLoad, onKind, onHistory, onCheckpoints }: { patientId: string; setPatientId: (value: string) => void; kind: 'medical' | 'audit'; rows: Record<string, unknown>[]; history: Record<string, unknown>[]; checkpoints: Record<string, unknown>[]; busy: boolean; onLoad: () => void; onKind: (value: 'medical' | 'audit') => void; onHistory: () => void; onCheckpoints: () => void }) {
  return <><PageTitle eyebrow="INDEPENDENT PATIENT CHAINS" title="Ledger explorer" detail="Medical history and access audit are separate signed ledgers. Ledger content contains event metadata and hashes." action={<div className="patient-lookup"><input aria-label="Patient ID" value={patientId} onChange={event => setPatientId(event.target.value)} /><button className="button button-primary" onClick={onLoad} disabled={busy}>Load ledger</button></div>} /><div className="tabs"><button className={kind === 'medical' ? 'selected' : ''} onClick={() => onKind('medical')}>Medical ledger</button><button className={kind === 'audit' ? 'selected' : ''} onClick={() => onKind('audit')}>Audit ledger</button></div><LedgerRows rows={rows} empty="Load a patient ledger to inspect signed blocks." /><div className="history-tools"><div className="button-row"><button className="button button-secondary" onClick={onCheckpoints} disabled={busy}>Show signed checkpoints</button>{kind === 'audit' && <button className="button button-secondary" onClick={onHistory} disabled={busy}>Show access events</button>}</div>{checkpoints.length > 0 && <LedgerRows rows={checkpoints} empty="No checkpoints." />}{history.length > 0 && <LedgerRows rows={history} empty="No access history." />}</div></>;
}

function LedgerRows({ rows, empty }: { rows: Record<string, unknown>[]; empty: string }) {
  if (!rows.length) return <EmptyState title="No ledger blocks loaded" detail={empty} />;
  return <section className="panel ledger-list">{rows.map((row, index) => <details key={String(row.block_id || row.event_id || index)} className="ledger-item"><summary><span className="ledger-index">{String(row.index ?? index).padStart(2, '0')}</span><div><strong>{String(row.event_type || row.action || 'Ledger event').replace(/_/g, ' ')}</strong><small>{displayDate(String(row.timestamp || row.created_at || ''))}</small></div><code>{String(row.current_hash || row.event_id || '').slice(0, 18)}…</code></summary><pre>{JSON.stringify(row, null, 2)}</pre></details>)}</section>;
}

function MigrationPage({ format, setFormat, text, setText, fileName, setFileName, result, busy, onSubmit }: { format: 'csv' | 'json' | 'fhir'; setFormat: (value: 'csv' | 'json' | 'fhir') => void; text: string; setText: (value: string) => void; fileName: string; setFileName: (value: string) => void; result: Record<string, unknown> | null; busy: boolean; onSubmit: (event: FormEvent<HTMLFormElement>) => void }) {
  return <><PageTitle eyebrow="SYNTHETIC-ONLY ADAPTER" title="Legacy import" detail="Import a fictional CSV, JSON or supported FHIR-shaped bundle. Imports are validated, deduplicated, and appended with provenance." /><div className="content-grid migration-grid"><form className="panel stack-form" onSubmit={onSubmit}><div className="panel-kicker">NEW IMPORT BATCH</div><label>Source format<select value={format} onChange={event => setFormat(event.target.value as 'csv' | 'json' | 'fhir')}><option value="csv">CSV</option><option value="json">JSON</option><option value="fhir">FHIR-shaped Bundle</option></select></label><label>Choose fixture file<input type="file" accept={format === 'csv' ? '.csv,text/csv' : '.json,application/json'} onChange={event => { const file = event.target.files?.[0]; if (file) { setFileName(file.name); void file.text().then(setText); } }} /></label>{fileName && <span className="form-hint">Loaded {fileName}</span>}<label>Or paste synthetic fixture content<textarea className="code-textarea" rows={11} value={text} onChange={event => { setText(event.target.value); setFileName(''); }} placeholder={format === 'csv' ? 'record_id,patient_id,record_type,occurred_at,summary' : '{"records": [...] }'} /></label><div className="synthetic-confirm"><span>✓</span><div><b>Synthetic data only</b><small>Only fictional demo data is accepted by this tool.</small></div></div><button className="button button-primary" disabled={busy || !text.trim()}>{busy ? 'Importing…' : 'Validate and import'}</button></form><section className="panel"><div className="panel-kicker">BATCH REPORT</div><h2>Import outcomes</h2>{result ? <><div className="import-stats"><div><b>{String(result.imported ?? 0)}</b><small>Imported</small></div><div><b>{String(result.duplicates ?? 0)}</b><small>Duplicates</small></div><div><b>{String(result.rejected ?? 0)}</b><small>Rejected</small></div></div><div className="report-status">Status: <strong>{String(result.status || 'complete')}</strong> · {String(result.received ?? 0)} received</div><pre className="report-json">{JSON.stringify(result, null, 2)}</pre></> : <EmptyState title="Waiting for a batch" detail="Choose or paste a synthetic fixture and the row-level result will appear here." />}</section></div></>;
}

function IntegrityPage({ patientId, setPatientId, recordId, setRecordId, active, verification, busy, onTamper, onReset }: { patientId: string; setPatientId: (value: string) => void; recordId: string; setRecordId: (value: string) => void; active: boolean; verification: Verification | null; busy: boolean; onTamper: () => void; onReset: () => void }) {
  return <><PageTitle eyebrow="CONTROLLED DEMONSTRATION" title="Integrity lab" detail="Alter a seeded synthetic record, run its cryptographic verification, then restore the record from its temporary backup." /><div className="content-grid"><section className="panel integrity-controls"><div className="warning-banner"><span>!</span><div><b>This intentionally corrupts demo data</b><small>Only the named seeded record is changed. Restore it after the demonstration.</small></div></div><label>Patient ID<input value={patientId} onChange={event => setPatientId(event.target.value)} /></label><label>Seeded record ID<input value={recordId} onChange={event => setRecordId(event.target.value)} /></label><div className="button-row"><button className="button button-danger" disabled={busy || active} onClick={onTamper}>Alter synthetic record</button><button className="button button-secondary" disabled={busy || !active} onClick={onReset}>Restore original record</button></div><p className="privacy-note">The API restricts these controls to hospital admins in demo mode and records the action in the audit ledger.</p></section><section className="panel"><div className="panel-kicker">VERIFICATION AFTER ACTION</div><h2>{active ? 'Mismatch should be detected' : 'Integrity result'}</h2>{verification ? <VerificationCard verification={verification} /> : <EmptyState title="No demo action yet" detail="Run the controlled tamper to see verification fail, then restore it to see verification return to VALID." />}</section></div></>;
}

function EmptyState({ title, detail }: { title: string; detail: string }) {
  return <div className="empty-state"><span>◎</span><strong>{title}</strong><p>{detail}</p></div>;
}

export default App;
