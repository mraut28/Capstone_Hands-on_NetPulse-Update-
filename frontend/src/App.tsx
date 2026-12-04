import { useEffect, useState } from 'react'
import './App.css'

type DeviceType = 'router' | 'switch' | 'server'
type DeviceStatus = 'online' | 'offline'

interface Device {
  device_id: string
  name: string
  device_type: DeviceType
  ip_address: string
  status: DeviceStatus
}

interface DeviceSummary {
  total_devices: number
  online_count: number
  offline_count: number
  device_types: DeviceType[]
}

interface DeviceTypeAnalytics {
  device_type: DeviceType
  online_count: number
  offline_count: number
}

interface DeviceAlertCount {
  device_id: string
  device_name: string
  alert_count: number
}

interface LatestAlert {
  alert_id: number
  device_id: string
  device_name: string
  message: string
  timestamp: string
}

interface DeviceAnalytics {
  total_devices: number
  online_count: number
  offline_count: number
  device_type_counts: DeviceTypeAnalytics[]
  total_alerts: number
  alert_counts_per_device: DeviceAlertCount[]
  repeated_alert_devices: DeviceAlertCount[]
  latest_alerts: LatestAlert[]
}

interface DeviceForm {
  device_id: string
  name: string
  device_type: DeviceType
  ip_address: string
  status: DeviceStatus
}

type LoadState =
  | { kind: 'loading' }
  | { kind: 'error'; message: string }
  | { kind: 'ready'; devices: Device[] }

type AnalyticsState =
  | { kind: 'loading' }
  | { kind: 'error'; message: string }
  | { kind: 'ready'; data: DeviceAnalytics }

const emptyDeviceForm: DeviceForm = {
  device_id: '',
  name: '',
  device_type: 'router',
  ip_address: '',
  status: 'online',
}

async function fetchDevices(
  filters: { search: string; status: DeviceStatus | ''; deviceType: DeviceType | '' },
  signal: AbortSignal,
): Promise<Device[]> {
  const query = new URLSearchParams()
  if (filters.search.trim()) query.set('search', filters.search.trim())
  if (filters.status) query.set('status', filters.status)
  if (filters.deviceType) query.set('device_type', filters.deviceType)
  const suffix = query.size ? `?${query.toString()}` : ''
  const response = await fetch(`/api/devices${suffix}`, { signal })
  if (!response.ok) throw new Error(await responseError(response))
  return (await response.json()) as Device[]
}

async function fetchSummary(signal: AbortSignal): Promise<DeviceSummary> {
  const response = await fetch('/api/devices/summary', { signal })
  if (!response.ok) throw new Error(await responseError(response))
  return (await response.json()) as DeviceSummary
}

async function fetchAnalytics(signal: AbortSignal): Promise<DeviceAnalytics> {
  const response = await fetch('/api/analytics/devices', { signal })
  if (!response.ok) throw new Error(await responseError(response))
  return (await response.json()) as DeviceAnalytics
}

async function responseError(response: Response): Promise<string> {
  try {
    const body: unknown = await response.json()
    if (body && typeof body === 'object' && 'detail' in body) {
      const detail = body.detail
      if (typeof detail === 'string') return detail
      if (Array.isArray(detail)) {
        return detail
          .map((item) => item && typeof item === 'object' && 'msg' in item ? String(item.msg) : String(item))
          .join('; ')
      }
    }
  } catch {
    return `The API responded with HTTP ${response.status}.`
  }
  return `The API responded with HTTP ${response.status}.`
}

function isIPv4Address(value: string): boolean {
  const octets = value.split('.')
  return octets.length === 4 && octets.every((octet) => /^\d{1,3}$/.test(octet) && Number(octet) <= 255)
}

function App() {
  const [inventory, setInventory] = useState<LoadState>({ kind: 'loading' })
  const [summary, setSummary] = useState<DeviceSummary | null>(null)
  const [summaryError, setSummaryError] = useState('')
  const [analytics, setAnalytics] = useState<AnalyticsState>({ kind: 'loading' })
  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState<DeviceStatus | ''>('')
  const [typeFilter, setTypeFilter] = useState<DeviceType | ''>('')
  const [refreshToken, setRefreshToken] = useState(0)
  const [formOpen, setFormOpen] = useState(false)
  const [form, setForm] = useState<DeviceForm>(emptyDeviceForm)
  const [formError, setFormError] = useState('')
  const [successMessage, setSuccessMessage] = useState('')
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => {
    const controller = new AbortController()
    const timeout = window.setTimeout(() => {
      setInventory({ kind: 'loading' })
      fetchDevices({ search, status: statusFilter, deviceType: typeFilter }, controller.signal)
        .then((devices) => setInventory({ kind: 'ready', devices }))
        .catch((error: unknown) => {
          if (controller.signal.aborted) return
          const message = error instanceof Error ? error.message : 'Unknown error.'
          setInventory({ kind: 'error', message })
        })
    }, search.trim() ? 250 : 0)
    return () => {
      window.clearTimeout(timeout)
      controller.abort()
    }
  }, [search, statusFilter, typeFilter, refreshToken])

  useEffect(() => {
    const controller = new AbortController()
    setSummaryError('')
    fetchSummary(controller.signal)
      .then(setSummary)
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setSummaryError(error instanceof Error ? error.message : 'Unknown error.')
      })
    return () => controller.abort()
  }, [refreshToken])

  useEffect(() => {
    const controller = new AbortController()
    setAnalytics({ kind: 'loading' })
    fetchAnalytics(controller.signal)
      .then((data) => setAnalytics({ kind: 'ready', data }))
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setAnalytics({
          kind: 'error',
          message: error instanceof Error ? error.message : 'Unknown error.',
        })
      })
    return () => controller.abort()
  }, [refreshToken])

  function clearForm() {
    setForm(emptyDeviceForm)
    setFormError('')
  }

  async function submitDevice(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setFormError('')
    setSuccessMessage('')
    if (!form.device_id.trim() || !form.name.trim()) {
      setFormError('Enter a device ID and name.')
      return
    }
    if (!isIPv4Address(form.ip_address.trim())) {
      setFormError('Enter a valid IPv4 address, such as 192.168.10.1.')
      return
    }

    setSubmitting(true)
    try {
      const response = await fetch('/api/devices', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          ...form,
          device_id: form.device_id.trim(),
          name: form.name.trim(),
          ip_address: form.ip_address.trim(),
        }),
      })
      if (!response.ok) throw new Error(await responseError(response))
      setSuccessMessage(`${form.device_id.trim()} was registered.`)
      setForm(emptyDeviceForm)
      setFormOpen(false)
      setRefreshToken((token) => token + 1)
    } catch (error) {
      setFormError(error instanceof Error ? error.message : 'Could not register the device.')
    } finally {
      setSubmitting(false)
    }
  }

  const hasFilters = Boolean(search.trim() || statusFilter || typeFilter)

  return (
    <main className="dashboard">
      <header className="dashboard-header">
        <div>
          <p className="eyebrow">NETWORK OPERATIONS</p>
          <h1>NetPulse</h1>
          <p className="subtitle">Device inventory</p>
        </div>
        <div className="header-actions">
          <span className={`system-state system-state-${inventory.kind}`} aria-live="polite">
            <span className="system-light" aria-hidden="true" />
            {inventory.kind === 'ready' ? 'API connected' : inventory.kind === 'error' ? 'API unavailable' : 'Connecting'}
          </span>
          <button
            className="button button-primary"
            type="button"
            onClick={() => {
              clearForm()
              setSuccessMessage('')
              setFormOpen(true)
            }}
          >
            <span aria-hidden="true">+</span> Add Device
          </button>
        </div>
      </header>

      {successMessage && <p className="notice" role="status">{successMessage}</p>}
      {summaryError && <p className="error summary-error" role="alert">Summary unavailable. {summaryError}</p>}

      <section aria-label="Device summary" className="cards">
        <article className="card">
          <h2>Total Devices</h2>
          <p className="count" aria-live="polite">{summary?.total_devices ?? '--'}</p>
        </article>
        <article className="card card-online">
          <h2>Online Devices</h2>
          <p className="count" aria-live="polite">{summary?.online_count ?? '--'}</p>
        </article>
        <article className="card card-offline">
          <h2>Offline Devices</h2>
          <p className="count" aria-live="polite">{summary?.offline_count ?? '--'}</p>
        </article>
      </section>

      <section aria-labelledby="analytics-heading" className="analytics-section">
        <div className="section-heading analytics-heading">
          <div>
            <p className="eyebrow">OPERATIONS</p>
            <h2 id="analytics-heading">Device and alert analytics</h2>
          </div>
        </div>
        {analytics.kind === 'loading' && (
          <p className="state-message" role="status">Loading analytics…</p>
        )}
        {analytics.kind === 'error' && (
          <p className="error state-message" role="alert">
            Could not load analytics. {analytics.message}
          </p>
        )}
        {analytics.kind === 'ready' && (
          <>
            <div className="analytics-metrics" aria-label="Alert totals">
              <div>
                <span>Total alerts</span>
                <strong>{analytics.data.total_alerts}</strong>
              </div>
              <div>
                <span>Repeated-alert devices</span>
                <strong>{analytics.data.repeated_alert_devices.length}</strong>
              </div>
            </div>
            <div className="analytics-layout">
              <section className="analytics-panel" aria-labelledby="type-analytics-heading">
                <h3 id="type-analytics-heading">Devices by type and status</h3>
                {analytics.data.device_type_counts.map((item) => {
                  const typeTotal = item.online_count + item.offline_count
                  const maxTypeTotal = Math.max(
                    1,
                    ...analytics.data.device_type_counts.map(
                      (count) => count.online_count + count.offline_count,
                    ),
                  )
                  return (
                    <div className="type-analytics-row" key={item.device_type}>
                      <span className="type-analytics-name">{item.device_type}</span>
                      <div
                        className="stacked-track"
                        role="img"
                        aria-label={`${item.device_type}: ${item.online_count} online, ${item.offline_count} offline`}
                      >
                        <span
                          className="stacked-online"
                          style={{ width: `${(item.online_count / maxTypeTotal) * 100}%` }}
                        />
                        <span
                          className="stacked-offline"
                          style={{ width: `${(item.offline_count / maxTypeTotal) * 100}%` }}
                        />
                      </div>
                      <span className="type-analytics-count">{typeTotal}</span>
                    </div>
                  )
                })}
                <div className="chart-legend" aria-label="Status legend">
                  <span><i className="legend-online" /> Online</span>
                  <span><i className="legend-offline" /> Offline</span>
                </div>
              </section>

              <section className="analytics-panel alert-analytics" aria-labelledby="repeated-alerts-heading">
                <h3 id="repeated-alerts-heading">Repeated-alert devices</h3>
                {analytics.data.repeated_alert_devices.length === 0 ? (
                  <p className="analytics-empty">No devices have repeated alerts.</p>
                ) : (
                  <div className="table-wrap analytics-table-wrap">
                    <table>
                      <caption className="visually-hidden">Devices with multiple alerts</caption>
                      <thead>
                        <tr>
                          <th scope="col">Device</th>
                          <th scope="col">Alerts</th>
                        </tr>
                      </thead>
                      <tbody>
                        {analytics.data.repeated_alert_devices.map((device) => (
                          <tr key={device.device_id}>
                            <td>
                              <span className="device-id">{device.device_id}</span>
                              <span className="analytics-device-name">{device.device_name}</span>
                            </td>
                            <td className="analytics-count">{device.alert_count}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>
            </div>

            <section className="analytics-panel latest-analytics" aria-labelledby="latest-alerts-heading">
              <h3 id="latest-alerts-heading">Latest alerts</h3>
              {analytics.data.latest_alerts.length === 0 ? (
                <p className="analytics-empty">No alerts recorded.</p>
              ) : (
                <ol className="latest-alert-list">
                  {analytics.data.latest_alerts.map((alert) => (
                    <li key={alert.alert_id}>
                      <div>
                        <span className="device-id">{alert.device_id}</span>
                        <span className="analytics-device-name">{alert.device_name}</span>
                        <p>{alert.message}</p>
                      </div>
                      <time dateTime={alert.timestamp}>
                        {new Date(alert.timestamp).toLocaleString()}
                      </time>
                    </li>
                  ))}
                </ol>
              )}
            </section>
          </>
        )}
      </section>

      {formOpen && (
        <section className="registration" aria-labelledby="registration-heading">
          <div className="section-heading">
            <div>
              <p className="eyebrow">INVENTORY</p>
              <h2 id="registration-heading">Register a device</h2>
            </div>
            <button
              className="button button-quiet"
              type="button"
              onClick={() => {
                setFormOpen(false)
                clearForm()
              }}
            >
              Close
            </button>
          </div>
          <form className="device-form" onSubmit={submitDevice}>
            <label>
              Device ID
              <input
                autoComplete="off"
                maxLength={100}
                name="device_id"
                onChange={(event) => setForm({ ...form, device_id: event.target.value })}
                placeholder="RTR-106"
                required
                value={form.device_id}
              />
            </label>
            <label>
              Device name
              <input
                autoComplete="off"
                maxLength={100}
                name="name"
                onChange={(event) => setForm({ ...form, name: event.target.value })}
                placeholder="Chennai-Edge-Router"
                required
                value={form.name}
              />
            </label>
            <label>
              Device type
              <select
                name="device_type"
                onChange={(event) => setForm({ ...form, device_type: event.target.value as DeviceType })}
                value={form.device_type}
              >
                <option value="router">Router</option>
                <option value="switch">Switch</option>
                <option value="server">Server</option>
              </select>
            </label>
            <label>
              IPv4 address
              <input
                autoComplete="off"
                inputMode="decimal"
                name="ip_address"
                onChange={(event) => setForm({ ...form, ip_address: event.target.value })}
                placeholder="192.168.80.10"
                required
                value={form.ip_address}
              />
            </label>
            <label>
              Initial status
              <select
                name="status"
                onChange={(event) => setForm({ ...form, status: event.target.value as DeviceStatus })}
                value={form.status}
              >
                <option value="online">Online</option>
                <option value="offline">Offline</option>
              </select>
            </label>
            {formError && <p className="error form-error" role="alert">{formError}</p>}
            <div className="form-actions">
              <button className="button button-primary" disabled={submitting} type="submit">
                {submitting ? 'Registering…' : 'Register Device'}
              </button>
            </div>
          </form>
        </section>
      )}

      <section aria-labelledby="inventory-heading" className="inventory">
        <div className="section-heading inventory-heading">
          <div>
            <p className="eyebrow">ASSETS</p>
            <h2 id="inventory-heading">Device inventory</h2>
          </div>
          {inventory.kind === 'ready' && (
            <span className="result-count" aria-live="polite">{inventory.devices.length} shown</span>
          )}
        </div>

        <div className="filters">
          <label className="search-field">
            Search devices
            <input
              autoComplete="off"
              onChange={(event) => setSearch(event.target.value)}
              placeholder="Name, device ID, or IP address"
              type="search"
              value={search}
            />
          </label>
          <label>
            Status
            <select value={statusFilter} onChange={(event) => setStatusFilter(event.target.value as DeviceStatus | '')}>
              <option value="">All statuses</option>
              <option value="online">Online</option>
              <option value="offline">Offline</option>
            </select>
          </label>
          <label>
            Device type
            <select value={typeFilter} onChange={(event) => setTypeFilter(event.target.value as DeviceType | '')}>
              <option value="">All types</option>
              <option value="router">Router</option>
              <option value="switch">Switch</option>
              <option value="server">Server</option>
            </select>
          </label>
          <button
            className="button button-quiet clear-button"
            disabled={!hasFilters}
            onClick={() => {
              setSearch('')
              setStatusFilter('')
              setTypeFilter('')
            }}
            type="button"
          >
            Clear Filters
          </button>
        </div>

        {inventory.kind === 'loading' && <p className="state-message" role="status">Loading devices…</p>}
        {inventory.kind === 'error' && (
          <p role="alert" className="error state-message">Could not load devices. {inventory.message}</p>
        )}
        {inventory.kind === 'ready' && inventory.devices.length === 0 && (
          <p className="state-message" role="status">
            {hasFilters ? 'No devices match these filters.' : 'No devices have been registered yet.'}
          </p>
        )}
        {inventory.kind === 'ready' && inventory.devices.length > 0 && (
          <div className="table-wrap">
            <table>
              <caption className="visually-hidden">Registered network devices</caption>
              <thead>
                <tr>
                  <th scope="col">Device ID</th>
                  <th scope="col">Name</th>
                  <th scope="col">Type</th>
                  <th scope="col">IP address</th>
                  <th scope="col">Status</th>
                </tr>
              </thead>
              <tbody>
                {inventory.devices.map((device) => (
                  <tr key={device.device_id}>
                    <td className="device-id">{device.device_id}</td>
                    <td>{device.name}</td>
                    <td>
                      <span className="device-type">
                        <span className={`type-mark type-mark-${device.device_type}`} aria-hidden="true">
                          {device.device_type === 'router' ? 'RT' : device.device_type === 'switch' ? 'SW' : 'SV'}
                        </span>
                        {device.device_type}
                      </span>
                    </td>
                    <td className="ip-address">{device.ip_address}</td>
                    <td>
                      <span className={`badge badge-${device.status}`}>{device.status}</span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </main>
  )
}

export default App
