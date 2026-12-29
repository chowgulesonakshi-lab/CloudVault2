import { useCallback, useEffect, useMemo, useState } from "react";
import axios from "axios";
import SavingsSimulator from "./SavingsSimulator";

const API_URL = (import.meta.env.VITE_API_URL || "http://localhost:5000").replace(/\/$/, "") + "/api";
const GIB = 1024 ** 3;

const NAV_ITEMS = [
  { id: "overview", label: "Overview", icon: "⌂" },
  { id: "buckets", label: "Bucket analysis", icon: "▤" },
  { id: "optimization", label: "Optimization", icon: "✧" },
  { id: "simulator", label: "Savings simulator", icon: "▦" },
  { id: "lifecycle", label: "Lifecycle intelligence", icon: "◷" },
];

const formatBytes = (bytes) => {
  if (bytes === null || bytes === undefined) return "—";
  if (bytes === 0) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  const index = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
  return `${(bytes / (1024 ** index)).toFixed(2)} ${units[index]}`;
};

const formatUsd = (value) => value === null || value === undefined
  ? "Unavailable"
  : new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 2 }).format(value);

function MetricCard({ icon, label, value, detail, tone = "violet" }) {
  return (
    <article className="metric-card">
      <div className={`metric-icon ${tone}`}>{icon}</div>
      <div className="metric-copy">
        <span>{label}</span>
        <strong>{value}</strong>
        <small>{detail}</small>
      </div>
    </article>
  );
}

function App() {
  const [activeTab, setActiveTab] = useState("overview");
  const [buckets, setBuckets] = useState([]);
  const [selectedBucket, setSelectedBucket] = useState("");
  const [scan, setScan] = useState(null);
  const [lifecycle, setLifecycle] = useState(null);
  const [apiState, setApiState] = useState("checking");
  const [loadingBuckets, setLoadingBuckets] = useState(false);
  const [loadingScan, setLoadingScan] = useState(false);
  const [loadingLifecycle, setLoadingLifecycle] = useState(false);
  const [error, setError] = useState("");

  const selectedBucketData = useMemo(
    () => buckets.find((bucket) => bucket.name === selectedBucket),
    [buckets, selectedBucket]
  );

  const loadBuckets = useCallback(async () => {
    setLoadingBuckets(true);
    setError("");
    try {
      const response = await axios.get(`${API_URL}/aws/s3/buckets`);
      const available = response.data.buckets || [];
      setBuckets(available);
      setSelectedBucket((current) =>
        available.some((bucket) => bucket.name === current) ? current : available[0]?.name || ""
      );
      setApiState("online");
      if (!available.length) {
        setScan(null);
        setLifecycle(null);
      }
    } catch (requestError) {
      setApiState("offline");
      setError(requestError.response?.data?.error || "Could not reach AWS S3. Check the backend, AWS credentials and IAM permissions.");
    } finally {
      setLoadingBuckets(false);
    }
  }, []);

  const runStorageScan = useCallback(async () => {
    if (!selectedBucket) return;
    setLoadingScan(true);
    setError("");
    setScan(null);
    setLifecycle(null);
    try {
      const response = await axios.get(
        `${API_URL}/aws/s3/buckets/${encodeURIComponent(selectedBucket)}/full-storage-analysis`,
        { params: { max_objects: 5000, candidate_age_days: 90 } }
      );
      setScan(response.data);
      setApiState("online");
    } catch (requestError) {
      setError(requestError.response?.data?.error || "Storage inventory scan failed.");
    } finally {
      setLoadingScan(false);
    }
  }, [selectedBucket]);

  const loadLifecycle = useCallback(async () => {
    if (!selectedBucket) return;
    setLoadingLifecycle(true);
    setError("");
    try {
      const response = await axios.get(
        `${API_URL}/aws/s3/buckets/${encodeURIComponent(selectedBucket)}/lifecycle-analysis`
      );
      setLifecycle(response.data);
    } catch (requestError) {
      setError(requestError.response?.data?.error || "Lifecycle policy analysis failed.");
    } finally {
      setLoadingLifecycle(false);
    }
  }, [selectedBucket]);

  useEffect(() => {
    loadBuckets();
  }, [loadBuckets]);

  useEffect(() => {
    setScan(null);
    setLifecycle(null);
  }, [selectedBucket]);

  const analysis = scan?.analysis;
  const inventory = scan?.inventory;
  const optimization = analysis?.optimization_summary;
  const storageClasses = analysis?.storage_classes || {};
  const bucketCount = buckets.length;

  const renderLifecycle = () => (
    <section className="panel">
      <div className="panel-heading">
        <div>
          <p className="eyebrow">READ-ONLY POLICY REVIEW</p>
          <h2>Lifecycle intelligence</h2>
          <p>Inspect the selected bucket's existing S3 lifecycle rules and review advisory findings.</p>
        </div>
        <button className="button button-primary" onClick={loadLifecycle} disabled={!selectedBucket || loadingLifecycle}>
          {loadingLifecycle ? "Analyzing…" : "Analyze lifecycle rules"}
        </button>
      </div>
      {!lifecycle ? (
        <div className="empty-state"><span className="empty-symbol">◷</span><h3>No lifecycle analysis loaded</h3><p>Select a bucket and run the read-only analysis.</p></div>
      ) : (
        <>
          <div className="mini-metrics">
            <div><span>Total rules</span><strong>{lifecycle.analysis.rule_count}</strong></div>
            <div><span>Enabled</span><strong>{lifecycle.analysis.enabled_rule_count}</strong></div>
            <div><span>Disabled</span><strong>{lifecycle.analysis.disabled_rule_count}</strong></div>
            <div><span>Review findings</span><strong>{lifecycle.analysis.recommendation_count}</strong></div>
          </div>
          {lifecycle.analysis.recommendations.length === 0 ? (
            <p className="success-note">No lifecycle review findings were returned for this configuration.</p>
          ) : (
            <div className="finding-list">
              {lifecycle.analysis.recommendations.map((item, index) => (
                <article className="finding" key={`${item.rule_id || "bucket"}-${item.code}-${index}`}>
                  <span className={`severity severity-${item.severity}`}>{item.severity}</span>
                  <div><strong>{item.message}</strong><p>{item.suggestion}</p><small>{item.rule_id ? `Rule: ${item.rule_id}` : "Bucket-level finding"}</small></div>
                </article>
              ))}
            </div>
          )}
          <p className="disclaimer">Analysis is advisory. It does not evaluate object access frequency or retention obligations and does not modify S3.</p>
        </>
      )}
    </section>
  );

  const renderBucketTable = () => (
    <section className="panel">
      <div className="panel-heading">
        <div><p className="eyebrow">AWS ACCOUNT</p><h2>Your S3 buckets</h2><p>Choose a bucket to inspect its object inventory.</p></div>
        <button className="button button-quiet" onClick={loadBuckets} disabled={loadingBuckets}>{loadingBuckets ? "Refreshing…" : "↻ Refresh"}</button>
      </div>
      {buckets.length === 0 ? (
        <div className="empty-state"><span className="empty-symbol">▤</span><h3>No buckets available</h3><p>Connect an AWS identity with permission to list S3 buckets.</p></div>
      ) : (
        <div className="bucket-list">
          {buckets.map((bucket) => (
            <button key={bucket.name} className={`bucket-row ${selectedBucket === bucket.name ? "selected" : ""}`} onClick={() => setSelectedBucket(bucket.name)}>
              <span className="bucket-glyph">▤</span><span className="bucket-name"><strong>{bucket.name}</strong><small>Created {bucket.created_at ? new Date(bucket.created_at).toLocaleDateString() : "date unavailable"}</small></span><span className="bucket-select">{selectedBucket === bucket.name ? "Selected" : "Inspect →"}</span>
            </button>
          ))}
        </div>
      )}
    </section>
  );

  const renderOverview = () => (
    <>
      <section className="welcome-panel">
        <div className="welcome-copy">
          <span className="welcome-tag"><i /> CLOUD STORAGE INTELLIGENCE</span>
          <h1>Understand your storage.<br /><em>Control your costs.</em></h1>
          <p>Analyze AWS S3 inventory, uncover optimization opportunities, and model potential savings before making changes.</p>
          <div className="welcome-actions">
            <button className="button button-primary" onClick={runStorageScan} disabled={!selectedBucket || loadingScan}>{loadingScan ? "Scanning inventory…" : "Analyze selected bucket ↗"}</button>
            <button className="button button-outline" onClick={() => setActiveTab("buckets")}>Explore buckets</button>
          </div>
        </div>
        <div className="orbital-art" aria-hidden="true"><div className="orbit orbit-one" /><div className="orbit orbit-two" /><div className="storage-core"><span>☁</span><strong>S3</strong><small>STORAGE</small></div><div className="orbit-node node-a">↗</div><div className="orbit-node node-b">▥</div><div className="orbit-node node-c">◈</div></div>
      </section>

      <div className="metric-grid">
        <MetricCard icon="▤" label="S3 buckets" value={bucketCount} detail="Visible to configured AWS identity" />
        <MetricCard icon="▦" label="Scanned objects" value={inventory ? inventory.object_count.toLocaleString() : "—"} detail={inventory ? (inventory.scan_complete ? "Complete scan" : "Partial scan · limit reached") : "Run an inventory scan"} tone="blue" />
        <MetricCard icon="◈" label="Storage footprint" value={inventory ? formatBytes(inventory.total_size_bytes) : "—"} detail={inventory ? "From scanned object metadata" : "Awaiting inventory"} tone="amber" />
        <MetricCard icon="↘" label="Potential monthly savings" value={optimization ? formatUsd(optimization.estimated_monthly_savings_usd) : "—"} detail={optimization ? "Capacity-only estimate · USD" : "Requires inventory and configured rates"} tone="green" />
      </div>

      <div className="content-grid">
        <section className="panel overview-panel">
          <div className="panel-heading"><div><p className="eyebrow">INVENTORY SNAPSHOT</p><h2>Storage overview</h2><p>{scan ? `${scan.bucket} · ${inventory.pages_scanned} page(s) scanned` : "Your bucket metrics will appear after a scan."}</p></div><span className={`scope-pill ${inventory?.scan_complete ? "complete" : ""}`}>{inventory ? (inventory.scan_complete ? "Complete" : "Partial") : "Not scanned"}</span></div>
          {analysis ? (
            <>
              <div className="storage-total"><strong>{formatBytes(inventory.total_size_bytes)}</strong><span>{inventory.object_count.toLocaleString()} objects scanned</span></div>
              <div className="class-bars">
                {Object.entries(storageClasses).map(([name, item]) => {
                  const share = inventory.total_size_bytes ? (item.size_bytes / inventory.total_size_bytes) * 100 : 0;
                  return <div className="class-bar-row" key={name}><div><span>{name.replaceAll("_", " ")}</span><strong>{formatBytes(item.size_bytes)}</strong></div><div className="bar-track"><span style={{ width: `${share}%` }} /></div><small>{share.toFixed(1)}% · {item.object_count} objects</small></div>;
                })}
              </div>
              <div className="panel-footnote">This is a bounded inventory snapshot, not a historical usage chart. {inventory.scan_complete ? "The requested bucket scan completed." : "The scan reached its object limit; figures cover only the scanned subset."}</div>
            </>
          ) : <div className="empty-state compact"><span className="empty-symbol">▥</span><h3>Inventory not loaded</h3><p>Choose a bucket, then analyze it to populate real storage metrics.</p></div>}
        </section>

        <section className="panel intelligence-panel">
          <div className="panel-heading"><div><p className="eyebrow">ANALYSIS TOOLS</p><h2>Storage intelligence</h2></div><span className="live-indicator"><i /> READ ONLY</span></div>
          <button className="tool-row" onClick={() => { setActiveTab("lifecycle"); loadLifecycle(); }}><span className="tool-icon green">◷</span><span><strong>Lifecycle policy analysis</strong><small>Review existing rules and gaps</small></span><b>→</b></button>
          <button className="tool-row" onClick={() => setActiveTab("optimization")}><span className="tool-icon purple">✧</span><span><strong>Storage optimization</strong><small>{analysis ? `${analysis.recommendation_count} review candidates found` : "Identify objects for review"}</small></span><b>→</b></button>
          <button className="tool-row" onClick={() => setActiveTab("simulator")}><span className="tool-icon amber">▦</span><span><strong>Savings simulation</strong><small>Compare hypothetical storage classes</small></span><b>→</b></button>
          <button className="tool-row" onClick={() => setActiveTab("buckets")}><span className="tool-icon blue">▤</span><span><strong>Bucket inventory</strong><small>Explore buckets and object metadata</small></span><b>→</b></button>
          <div className="insight-callout"><span>KEY INSIGHT</span><strong>{optimization ? `${optimization.candidate_count} object(s) are review candidates.` : "Start with a bounded S3 inventory scan."}</strong><p>{optimization ? "Last-modified age is not proof of infrequent access. Validate retrieval patterns before any transition." : "CloudVault reports only data returned by AWS. No object is moved or modified."}</p></div>
        </section>
      </div>
      {renderBucketTable()}
    </>
  );

  const renderOptimization = () => (
    <section className="panel">
      <div className="panel-heading"><div><p className="eyebrow">MANUAL REVIEW ONLY</p><h2>Storage optimization</h2><p>Review object-level candidates from the selected bucket's bounded inventory scan.</p></div><button className="button button-primary" onClick={runStorageScan} disabled={!selectedBucket || loadingScan}>{loadingScan ? "Scanning…" : "Run inventory scan"}</button></div>
      {!analysis ? <div className="empty-state"><span className="empty-symbol">✧</span><h3>No optimization analysis yet</h3><p>Run an inventory scan to identify review candidates.</p></div> : <>
        <div className="mini-metrics"><div><span>Review candidates</span><strong>{analysis.recommendation_count}</strong></div><div><span>Candidate storage</span><strong>{formatBytes(optimization.candidate_size_bytes)}</strong></div><div><span>Estimated monthly savings</span><strong>{formatUsd(optimization.estimated_monthly_savings_usd)}</strong></div></div>
        <div className="candidate-list">{analysis.recommendations.map((item) => <article className="candidate-row" key={item.key}><div><strong>{item.key}</strong><p>{item.reason}</p><small>{item.age_days} days since last modification · {formatBytes(item.size_bytes)}</small></div><div className="candidate-value"><strong>{formatUsd(item.estimated_monthly_savings_usd)}</strong><small>potential / month</small></div></article>)}</div>
        <p className="disclaimer">These are review candidates, not automated recommendations to change storage class. Last-modified age does not reveal access frequency. Retrieval, minimum-duration and other charges are excluded.</p>
      </>}
    </section>
  );

  return (
    <div className="dashboard-shell">
      <aside className="sidebar">
        <a className="brand-lockup" href="#" onClick={(event) => { event.preventDefault(); setActiveTab("overview"); }}><span className="brand-mark">☁</span><span><strong>CloudVault <b>2</b></strong><small>S3 STORAGE INTELLIGENCE</small></span></a>
        <div className="nav-caption">WORKSPACE</div>
        <nav>{NAV_ITEMS.map((item) => <button key={item.id} className={activeTab === item.id ? "nav-item active" : "nav-item"} onClick={() => setActiveTab(item.id)}><span>{item.icon}</span>{item.label}</button>)}</nav>
        <div className="sidebar-bottom"><div className="aws-mark">POWERED BY <strong>aws</strong></div><div className="connection-card"><span className={`connection-dot ${apiState}`} /><div><strong>{apiState === "online" ? "API connected" : apiState === "checking" ? "Checking API" : "API unavailable"}</strong><small>{bucketCount} bucket(s) visible</small></div></div></div>
      </aside>

      <main className="dashboard-main">
        <header className="topbar"><div><span className="breadcrumb">CloudVault 2</span><span className="breadcrumb-divider">/</span><strong>{NAV_ITEMS.find((item) => item.id === activeTab)?.label}</strong></div><div className="topbar-actions"><span className="region-label">{selectedBucketData?.name || "No bucket selected"}</span><button className="avatar" aria-label="Profile">S</button></div></header>
        <div className="page-content">
          {error && <div className="error-banner" role="alert"><span>!</span>{error}<button onClick={() => setError("")} aria-label="Dismiss error">×</button></div>}
          {activeTab === "overview" && renderOverview()}
          {activeTab === "buckets" && renderBucketTable()}
          {activeTab === "optimization" && renderOptimization()}
          {activeTab === "simulator" && <SavingsSimulator />}
          {activeTab === "lifecycle" && <>{renderBucketTable()}{renderLifecycle()}</>}
        </div>
        <footer className="dashboard-footer"><span>CloudVault 2 · AWS S3 Storage Intelligence</span><span>Read-only analysis · No automatic AWS changes</span></footer>
      </main>
    </div>
  );
}

export default App;
