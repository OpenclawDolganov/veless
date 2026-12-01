/* Маршрутизация и защита по ролям.
 *
 * Прораб не видит дашборд: после входа попадает сразу в «Ежедневный отчёт».
 * Офисные экраны закрыты прорабу (403), администрирование — только admin.
 */
import React, { useState } from 'react';
import { BrowserRouter, Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { AppProvider, useApp, useToast } from './store';
import { I18nProvider } from './i18n';
import Layout from './components/Layout';
import { Btn, Field, Input, Modal, Notice, Toasts } from './components/ui';
import { post, errText } from './api';

import Login from './pages/Login';
import DailyReport from './pages/DailyReport';
import ReportsList from './pages/ReportsList';
import ReportDetail from './pages/ReportDetail';
import FactsJournal from './pages/FactsJournal';
import FactDetail from './pages/FactDetail';
import Headcount from './pages/Headcount';
import DailyHeadcount from './pages/DailyHeadcount';
import WorkersTimesheet from './pages/WorkersTimesheet';
import Structure from './pages/Structure';
import Concrete from './pages/Concrete';
import Rebar from './pages/Rebar';
import ShopMyDay from './pages/ShopMyDay';
import Dashboard from './pages/Dashboard';
import Progress from './pages/Progress';
import ReportsCenter from './pages/ReportsCenter';
import Refs from './pages/Refs';
import ImportExcel from './pages/ImportExcel';
import Users from './pages/Users';
import Audit from './pages/Audit';
import Phase2 from './pages/Phase2';
import Profile from './pages/Profile';
import NotFound from './pages/NotFound';

export function Require({ roles, children }) {
  const app = useApp();
  const loc = useLocation();
  if (!app.user) return <Navigate to="/login" replace state={{ from: loc.pathname }} />;
  if (roles && !roles.includes(app.role)) {
    return (
      <Notice kind="err" title="403 · Доступ запрещён">
        Раздел доступен ролям: {roles.join(', ')}. Ваша роль — {app.user.role_title || app.role}.
      </Notice>
    );
  }
  return children;
}

const OFFICE = ['engineer', 'manager', 'admin'];
const ADMIN = ['admin'];
const EDIT = ['engineer', 'admin'];

/* Принудительная смена пароля при первом входе (bootstrap-админ DEMO_USERS=0):
 * модальное окно нельзя закрыть, пока пароль не изменён. */
function ForcePassword() {
  const app = useApp();
  const { toast } = useToast();
  const [cur, setCur] = useState('');
  const [np, setNp] = useState('');
  const [np2, setNp2] = useState('');
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    if (np.length < 6) { toast('Новый пароль — не короче 6 символов', 'err'); return; }
    if (np !== np2) { toast('Пароли не совпадают', 'err'); return; }
    setBusy(true);
    try {
      await post('/api/auth/change-password', { current_password: cur, new_password: np });
      app.endSession();
      toast('Пароль изменён. Войдите с новым паролем.', 'ok');
    } catch (e) { toast(errText(e), 'err', 8000); } finally { setBusy(false); }
  };
  return (
    <Modal open onClose={() => {}} narrow title="Требуется смена пароля">
      <Notice kind="warn">
        Учётная запись создана с временным паролем. Задайте собственный пароль —
        требование безопасности при первом входе.
      </Notice>
      <Field label="Текущий (временный) пароль">
        <Input type="password" value={cur} autoComplete="current-password"
          onChange={(e) => setCur(e.target.value)} />
      </Field>
      <Field label="Новый пароль (не короче 6 символов)">
        <Input type="password" value={np} autoComplete="new-password"
          onChange={(e) => setNp(e.target.value)} />
      </Field>
      <Field label="Повторите новый пароль">
        <Input type="password" value={np2} autoComplete="new-password"
          onChange={(e) => setNp2(e.target.value)} />
      </Field>
      <div className="btn-row" style={{ justifyContent: 'flex-end' }}>
        <Btn kind="primary" busy={busy} disabled={!np || !np2} onClick={submit}>
          Сменить пароль
        </Btn>
      </div>
    </Modal>
  );
}

function Shell() {
  const app = useApp();
  if (app.booting) {
    return <div className="boot"><span className="spinner" /> Загрузка профиля…</div>;
  }
  const landing = (app.user && app.user.landing) || (app.role === 'foreman' ? '/daily-report' : '/dashboard');
  return (
    <I18nProvider lang={app.lang} onLangChange={app.setLang}>
      <Routes>
        <Route path="/login" element={(app.token
          ? <Navigate to={landing} replace />
          : <Login />)} />
        <Route element={app.token ? <Layout /> : <Navigate to="/login" replace />}>
          <Route path="/" element={<Navigate to={landing} replace />} />
          <Route path="/daily-report" element={<Require><DailyReport /></Require>} />
          <Route path="/reports" element={<Require><ReportsList /></Require>} />
          <Route path="/reports/:rid" element={<Require><ReportDetail /></Require>} />
          <Route path="/facts" element={<Require><FactsJournal /></Require>} />
          <Route path="/facts/:fid" element={<Require><FactDetail /></Require>} />
          <Route path="/shop/my-day" element={<Require roles={['foreman', 'admin']}><ShopMyDay /></Require>} />
          <Route path="/dashboard" element={<Require roles={OFFICE}><Dashboard /></Require>} />
          <Route path="/progress" element={<Require roles={OFFICE}><Progress /></Require>} />
          <Route path="/headcount" element={<Require roles={OFFICE}><Headcount /></Require>} />
          <Route path="/daily-headcount" element={<Require roles={OFFICE}><DailyHeadcount /></Require>} />
          <Route path="/timesheet" element={<Require roles={OFFICE}><WorkersTimesheet /></Require>} />
          <Route path="/structure" element={<Require><Structure /></Require>} />
          <Route path="/work-places" element={<Navigate to="/structure" replace />} />
          <Route path="/concrete" element={<Require roles={OFFICE}><Concrete /></Require>} />
          <Route path="/rebar" element={<Require roles={OFFICE}><Rebar /></Require>} />
          <Route path="/reports-center" element={<Require roles={OFFICE}><ReportsCenter /></Require>} />
          <Route path="/refs" element={<Require roles={EDIT}><Refs /></Require>} />
          <Route path="/import" element={<Require roles={EDIT}><ImportExcel /></Require>} />
          <Route path="/users" element={<Require roles={ADMIN}><Users /></Require>} />
          <Route path="/audit" element={<Require roles={ADMIN}><Audit /></Require>} />
          <Route path="/phase2" element={<Require roles={OFFICE}><Phase2 /></Require>} />
          <Route path="/profile" element={<Require><Profile /></Require>} />
          <Route path="*" element={<NotFound />} />
        </Route>
      </Routes>
      {app.user && app.user.must_change_password && <ForcePassword />}
      <Toasts />
    </I18nProvider>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <AppProvider>
        <Shell />
      </AppProvider>
    </BrowserRouter>
  );
}
