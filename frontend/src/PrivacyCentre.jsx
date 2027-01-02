import React, { useCallback, useEffect, useRef, useState } from "react";
import { AlertTriangle, Download, FileText, LockKeyhole, ShieldCheck, Trash2 } from "lucide-react";
import { apiRequest, downloadDataExport } from "./api.js";

function PrivacyCentre({ user, onUserChange, onAccountDeleted }) {
  const [inventory, setInventory] = useState(null);
  const [consents, setConsents] = useState(null);
  const [requests, setRequests] = useState([]);
  const [config, setConfig] = useState(null);
  const initialProfile = React.useMemo(() => ({ name: user?.name || "", monthly_income: String(user?.monthly_income || 0) }), [user?.name, user?.monthly_income]);
  const [profile, setProfile] = useState(initialProfile);
  const [requestForm, setRequestForm] = useState({ request_type: "correction", message: "" });
  const [deletePassword, setDeletePassword] = useState("");
  const [deleteConfirmed, setDeleteConfirmed] = useState(false);
  const [showDeleteForm, setShowDeleteForm] = useState(false);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [operatorRequests, setOperatorRequests] = useState([]);

  const canManagePrivacy = user?.can_manage_privacy;
  const mountedRef = useRef(false);

  const reload = useCallback(async () => {
    setBusy(true);
    setError("");
    try {
      const [data, consentData, requestData, publicConfig] = await Promise.all([
        apiRequest("/privacy/data"),
        apiRequest("/privacy/consents"),
        apiRequest("/privacy/requests"),
        apiRequest("/privacy/config"),
      ]);
      setInventory(data);
      setConsents(consentData);
      setRequests(requestData);
      setConfig(publicConfig);
      if (canManagePrivacy) {
        setOperatorRequests(await apiRequest("/privacy/admin/requests"));
      } else {
        setOperatorRequests([]);
      }
    } catch (loadError) {
      setError(loadError.message || "Privacy information could not be loaded.");
    } finally {
      setBusy(false);
    }
  }, [canManagePrivacy]);

  // Initial load - use effect with empty deps to run once on mount
  useEffect(() => {
    if (!mountedRef.current) {
      mountedRef.current = true;
      reload();
    }
  }, [canManagePrivacy, reload]);

  async function saveProfile(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const updated = await apiRequest("/privacy/profile", {
        method: "PATCH",
        body: JSON.stringify({ name: profile.name.trim(), monthly_income: profile.monthly_income }),
      });
      onUserChange(updated);
      setNotice("Your profile details were updated.");
    } catch (saveError) {
      setError(saveError.message || "Your profile could not be updated.");
    } finally {
      setBusy(false);
    }
  }

  async function setAnalyticsConsent(granted) {
    setBusy(true);
    setError("");
    try {
      await apiRequest("/privacy/consents/optional_analytics", {
        method: "PUT", body: JSON.stringify({ granted }),
      });
      await reload();
      setNotice(granted ? "Your optional analytics choice was recorded." : "Optional analytics consent was withdrawn.");
    } catch (saveError) {
      setError(saveError.message || "Your privacy choice could not be saved.");
      setBusy(false);
    }
  }

  async function download(format) {
    setBusy(true);
    setError("");
    try {
      const blob = await downloadDataExport(format);
      const objectUrl = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = objectUrl;
      anchor.download = format === "csv" ? "smartspend-transactions.csv" : "smartspend-personal-data.json";
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(objectUrl);
      setNotice(format.toUpperCase() + " export downloaded to this device.");
    } catch (downloadError) {
      setError(downloadError.message || "Your data export could not be downloaded.");
    } finally {
      setBusy(false);
    }
  }

  async function submitRequest(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await apiRequest("/privacy/requests", {
        method: "POST", body: JSON.stringify(requestForm),
      });
      setRequestForm({ ...requestForm, message: "" });
      setNotice("Request " + result.id + " was recorded with status \u201c" + result.status + "\u201d. The service owner must review it.");
      const updated = await apiRequest("/privacy/requests");
      setRequests(updated);
    } catch (requestError) {
      setError(requestError.message || "Your privacy request could not be submitted.");
    } finally {
      setBusy(false);
    }
  }

  async function requestVerification() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await apiRequest("/auth/email-verification/request", { method: "POST" });
      setNotice(result.message);
    } catch (requestError) {
      setError(requestError.message || "Verification instructions could not be requested.");
    } finally {
      setBusy(false);
    }
  }

  async function updateOperatorRequest(requestId, status) {
    const publicMessage = window.prompt("Write a short status update visible to the account holder:");
    if (!publicMessage || publicMessage.trim().length < 3) return;
    setBusy(true);
    setError("");
    try {
      await apiRequest("/privacy/admin/requests/" + encodeURIComponent(requestId), {
        method: "PATCH", body: JSON.stringify({ status, public_message: publicMessage.trim() }),
      });
      await reload();
      setNotice("Privacy request updated. A notification was queued only if secure email delivery is configured.");
    } catch (updateError) {
      setError(updateError.message || "The privacy request could not be updated.");
    } finally {
      setBusy(false);
    }
  }

  async function deleteAccount(event) {
    event.preventDefault();
    if (!deleteConfirmed) {
      setError("Confirm that you understand this permanently deletes your SmartSpend account data.");
      return;
    }
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await apiRequest("/privacy/account", {
        method: "DELETE", body: JSON.stringify({ password: deletePassword }),
      });
      setNotice(result.message);
      setTimeout(onAccountDeleted, 1800);
    } catch (deleteError) {
      setError(deleteError.message || "Account deletion did not complete.");
      setBusy(false);
    }
  }

  return (
    <div className="page privacy-page">
      <div className="page-heading">
        <div>
          <h2 className="title-with-icon"><ShieldCheck size={22} className="title-icon" /><span>Privacy Centre</span></h2>
          <p>Review your information, control optional choices, download your data, or request a change.</p>
        </div>
      </div>

      {error && <div className="privacy-alert error" role="alert">{error}</div>}
      {notice && <div className="privacy-alert success" role="status">{notice}</div>}
      {busy && <p className="privacy-loading" role="status">Updating your privacy information\u2026</p>}

      <section className="card privacy-section">
        <div className="privacy-section-title"><div><h3>Email verification</h3><p>Account email addresses are not marked as verified until a single-use verification link is completed.</p></div><ShieldCheck size={20} /></div>
        <p className="privacy-note">Current status: {user?.email_verified ? "Verified" : "Not verified"}</p>
        {!user?.email_verified && <button className="secondary-button" type="button" onClick={requestVerification} disabled={busy}>Request verification email</button>}
      </section>

      <section className="card privacy-section">
        <div className="privacy-section-title"><div><h3>Information in your account</h3><p>Only your own account records are shown here.</p></div><LockKeyhole size={20} /></div>
        {inventory && <>
          <dl className="privacy-profile">
            <div><dt>Name</dt><dd>{inventory.profile.name}</dd></div>
            <div><dt>Email</dt><dd>{inventory.profile.email}</dd></div>
            <div><dt>Monthly income setting</dt><dd>\u20b9{Number(inventory.profile.monthly_income || 0).toLocaleString("en-IN")}</dd></div>
          </dl>
          <div className="privacy-record-list">
            {inventory.record_categories.map((item) => <div className="privacy-record-row" key={item.category}><div><strong>{item.category.replaceAll("_", " ")}</strong><span>{item.description}</span><small>Purpose: {item.purpose}</small></div><b>{item.records}</b></div>)}
          </div>
          <ul className="privacy-facts">{inventory.processing.map((fact) => <li key={fact}>{fact}</li>)}</ul>
          <p className="privacy-note">The app does not collect {inventory.not_collected_by_current_application.join(", ")}. The original password is not stored. Data sent to hosting and database providers is subject to their terms and backup retention.</p>
        </>}
      </section>

      <section className="card privacy-section">
        <div className="privacy-section-title"><div><h3>Correct your information</h3><p>Update your name and monthly income setting. Email changes need an email-verification flow that is not currently configured; submit a correction request below.</p></div><FileText size={20} /></div>
        <form className="privacy-form-grid" onSubmit={saveProfile}>
          <label>Your name<input required minLength="2" maxLength="80" value={profile.name} onChange={(event) => setProfile({ ...profile, name: event.target.value })} /></label>
          <label>Monthly income setting<input required type="number" min="0" step="0.01" value={profile.monthly_income} onChange={(event) => setProfile({ ...profile, monthly_income: event.target.value })} /></label>
          <button className="primary-button" type="submit" disabled={busy}>Save changes</button>
        </form>
      </section>

      <section className="card privacy-section">
        <div className="privacy-section-title"><div><h3>Download your data</h3><p>JSON includes profile, categories, transactions, budget, savings goal, tax records, consent history and your privacy requests. CSV contains your income and expense transactions.</p></div><Download size={20} /></div>
        <div className="privacy-actions"><button className="secondary-button" type="button" onClick={() => download("json")} disabled={busy}>Download JSON</button><button className="secondary-button" type="button" onClick={() => download("csv")} disabled={busy}>Download transactions CSV</button></div>
        <p className="privacy-note">Exports are created on request, delivered with no-store caching and are not retained by SmartSpend as export files.</p>
      </section>

      <section className="card privacy-section">
        <div className="privacy-section-title"><div><h3>Optional choices and consent history</h3><p>Optional analytics are not active in the current app. Turning this on records your choice but does not enable tracking. You can withdraw this choice here at any time.</p></div><ShieldCheck size={20} /></div>
        <label className="privacy-toggle"><input type="checkbox" checked={Boolean(consents?.choices?.optional_analytics)} onChange={(event) => setAnalyticsConsent(event.target.checked)} disabled={busy} /><span>Allow optional product analytics if SmartSpend adds this feature later</span></label>
        <p className="privacy-note">Service notice version: {consents?.notice_version || inventory?.notice_version || "loading"} \u00b7 Consent is recorded as an append-only event. Essential account processing is not bundled with this optional choice.</p>
        {!!consents?.history?.length && <ul className="privacy-history">{consents.history.map((event, index) => <li key={String(event.timestamp) + index}><span>{event.purpose.replaceAll("_", " ")} \u00b7 {event.action.replaceAll("_", " ")}</span><small>{event.notice_version} \u00b7 {event.timestamp ? new Date(event.timestamp).toLocaleString() : ""}</small></li>)}</ul>}
      </section>

      <section className="card privacy-section">
        <div className="privacy-section-title"><div><h3>Privacy requests and grievance</h3><p>Your requests are stored under your account with a visible status history. Staff operations require an explicitly granted privacy-operator role.</p></div><FileText size={20} /></div>
        {config?.privacy_contact_email ? <p className="privacy-note">Privacy contact: <a href={"mailto:" + config.privacy_contact_email}>{config.privacy_contact_email}</a></p> : <p className="privacy-note warning">A business privacy contact has not been configured. The request is stored, but the service owner must monitor it directly.</p>}
        <form className="privacy-request-form" onSubmit={submitRequest}>
          <label>Request type<select value={requestForm.request_type} onChange={(event) => setRequestForm({ ...requestForm, request_type: event.target.value })}><option value="access">Access request</option><option value="correction">Correction request</option><option value="erasure">Erasure request</option><option value="consent_withdrawal">Consent withdrawal</option><option value="grievance">Privacy grievance</option><option value="other">Other privacy request</option></select></label>
          <label>Details<textarea required minLength="10" maxLength="4000" rows="4" value={requestForm.message} onChange={(event) => setRequestForm({ ...requestForm, message: event.target.value })} placeholder="Describe what you need. Do not include passwords, PINs or OTPs." /></label>
          <button className="primary-button" type="submit" disabled={busy}>Submit privacy request</button>
        </form>
        {requests.length > 0 && <div className="privacy-history">{requests.map((request) => <article key={request.id}><div><strong>{request.type.replaceAll("_", " ")}</strong><span className={"privacy-status " + request.status}>{request.status.replaceAll("_", " ")}</span></div><p>{request.message}</p><small>Submitted {request.created_at ? new Date(request.created_at).toLocaleString() : ""}</small>{request.history?.map((entry, index) => <small key={request.id + "-" + index}>{entry.status.replaceAll("_", " ")} \u00b7 {entry.message || ""}</small>)}{["submitted", "acknowledged", "under_review", "additional_information_required"].includes(request.status) && <button className="secondary-button" type="button" disabled={busy} onClick={async () => { await apiRequest("/privacy/requests/" + encodeURIComponent(request.id) + "/cancel", { method: "POST" }); await reload(); }}>Cancel request</button>}</article>)}</div>}
        {user?.can_manage_privacy && <div className="privacy-history"><h4>Authorized operator queue</h4>{operatorRequests.map((item) => <article key={item.id}><div><strong>{item.type.replaceAll("_", " ")}</strong><span className={"privacy-status " + item.status}>{item.status.replaceAll("_", " ")}</span></div><p>Request {item.id} \u00b7 account #{item.user_id ?? "deleted"}</p><p>{item.message}</p><div className="privacy-actions">{["acknowledged", "under_review", "additional_information_required", "approved", "rejected", "completed"].map((next) => <button className="secondary-button" type="button" key={next} disabled={busy} onClick={() => updateOperatorRequest(item.id, next)}>{next.replaceAll("_", " ")}</button>)}</div>{item.history?.map((entry, index) => <small key={item.id + "-staff-" + index}>{entry.status} \u00b7 {entry.message || ""}{entry.staff_note ? " \u00b7 Internal: " + entry.staff_note : ""}</small>)}</article>)}</div>}
      </section>

      <section className="card privacy-section">
        <div className="privacy-section-title"><div><h3>Privacy Policy</h3><p>Read the full policy and current product disclosures.</p></div><FileText size={20} /></div>
        <p>SmartSpend stores the details you enter to provide financial tracking and calculations. The current code has no external AI provider, advertising tracker, payment gateway or data-sale feature. Third-party hosting and database processing, legal basis, processor agreements, retention periods, and contact details still need review by the service owner and qualified counsel.</p>
        <a className="privacy-policy-link" href="/privacy.html" target="_blank" rel="noreferrer">Open full Privacy Policy</a>
      </section>

      <section className="card privacy-section privacy-danger">
        <div className="privacy-section-title"><div><h3>Delete your account</h3><p>Requires your current password. This permanently removes your app profile and associated finance, tax, category, consent and request text records. Provider backups and infrastructure logs may follow separate retention schedules.</p></div><AlertTriangle size={20} /></div>
        {!showDeleteForm ? <button className="danger-button" type="button" onClick={() => setShowDeleteForm(true)}><Trash2 size={16} /> Delete my account</button> : <form className="privacy-delete-form" onSubmit={deleteAccount}>
          <label>Current password<input type="password" autoComplete="current-password" required maxLength="72" value={deletePassword} onChange={(event) => setDeletePassword(event.target.value)} /></label>
          <label className="privacy-toggle"><input type="checkbox" checked={deleteConfirmed} onChange={(event) => setDeleteConfirmed(event.target.checked)} /><span>I understand this permanently deletes my SmartSpend account and its records.</span></label>
          <div className="privacy-actions"><button className="danger-button" type="submit" disabled={busy || !deleteConfirmed}>Confirm permanent deletion</button><button className="secondary-button" type="button" disabled={busy} onClick={() => { setShowDeleteForm(false); setDeletePassword(""); setDeleteConfirmed(false); }}>Cancel</button></div>
        </form>}
      </section>

      <p className="privacy-disclaimer">This privacy centre provides product controls and disclosures; it is not a legal certification. The service owner must confirm applicable law, retention duties, processor contracts, grievance handling and incident procedures.</p>
    </div>
  );
}

export default PrivacyCentre;