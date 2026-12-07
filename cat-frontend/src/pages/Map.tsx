import { useEffect, useState, useRef, useCallback } from 'react'
import { useLiveData } from '../hooks/useLiveData'
import { useNavigate } from 'react-router-dom'
import AMapLoader from '@amap/amap-jsapi-loader'
import { MapPin, Navigation, Camera, BookOpen, Compass, PawPrint } from 'lucide-react'
import CatSpinner from '../components/CatSpinner'
import CatMarker, { catMarkerString } from '../components/illustrations/CatMarker'
import SightingPulse from '../components/SightingPulse'
import CampusMiniScene from '../components/CampusMiniScene'
import ImageWithShimmer from '../components/ImageWithShimmer'
import { getHeatmapData, getCats, getNearbyCats, getSightings } from '../api'
import { campusCenter, campusLocations } from '../campusLocations'

declare const AMap: any

const AMAP_KEY = import.meta.env.VITE_AMAP_KEY

const escapeHtml = (s) => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]))

// WGS-84 -> GCJ-02
const PI = Math.PI
const A = 6378245.0
const EE = 0.006693421622965943

function transformLat(x, y) {
  let ret = -100.0 + 2.0 * x + 3.0 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * Math.sqrt(Math.abs(x))
  ret += (20.0 * Math.sin(6.0 * x * PI) + 20.0 * Math.sin(2.0 * x * PI)) * 2.0 / 3.0
  ret += (20.0 * Math.sin(y * PI) + 40.0 * Math.sin(y / 3.0 * PI)) * 2.0 / 3.0
  ret += (160.0 * Math.sin(y / 12.0 * PI) + 320.0 * Math.sin(y * PI / 30.0)) * 2.0 / 3.0
  return ret
}

function transformLng(x, y) {
  let ret = 300.0 + x + 2.0 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * Math.sqrt(Math.abs(x))
  ret += (20.0 * Math.sin(6.0 * x * PI) + 20.0 * Math.sin(2.0 * x * PI)) * 2.0 / 3.0
  ret += (20.0 * Math.sin(x * PI) + 40.0 * Math.sin(x / 3.0 * PI)) * 2.0 / 3.0
  ret += (150.0 * Math.sin(x / 12.0 * PI) + 300.0 * Math.sin(x / 30.0 * PI)) * 2.0 / 3.0
  return ret
}

function outOfChina(lng, lat) {
  return (lng < 72.004 || lng > 137.8347 || lat < 0.8293 || lat > 55.8271)
}

function wgs84ToGcj02(wgsLng, wgsLat) {
  if (outOfChina(wgsLng, wgsLat)) return [wgsLng, wgsLat]
  let dLat = transformLat(wgsLng - 105.0, wgsLat - 35.0)
  let dLng = transformLng(wgsLng - 105.0, wgsLat - 35.0)
  const radLat = wgsLat / 180.0 * PI
  let magic = Math.sin(radLat)
  magic = 1 - EE * magic * magic
  const sqrtMagic = Math.sqrt(magic)
  dLat = (dLat * 180.0) / ((A * (1 - EE)) / (magic * sqrtMagic) * PI)
  dLng = (dLng * 180.0) / (A / sqrtMagic * Math.cos(radLat) * PI)
  return [wgsLng + dLng, wgsLat + dLat]
}

export default function Map() {
  const { revision } = useLiveData()
  const navigate = useNavigate()
  const [loading, setLoading] = useState(Boolean(AMAP_KEY))
  const [error, setError] = useState<string | null>(AMAP_KEY ? null : '未配置高德地图 Key，已切换校园点位浏览模式')
  const [showGeoModal, setShowGeoModal] = useState(false)
  const [geoLoading, setGeoLoading] = useState(false)
  const [days, setDays] = useState(0)
  const [mapReady, setMapReady] = useState(false)
  const [heatmapPoints, setHeatmapPoints] = useState<any[]>([])
  const [allCats, setAllCats] = useState<any[]>([])
  const [nearbyCats, setNearbyCats] = useState<any[]>([])
  const [recentSightings, setRecentSightings] = useState<any[]>([])
  const [showMiniScene, setShowMiniScene] = useState(false)
  const mapRef = useRef(null)
  const mapInstanceRef = useRef(null)
  const AMapRef = useRef(null)
  const catMarkersRef = useRef([])
  const clusterRef = useRef(null)

  const handleAllowLocation = useCallback(() => {
    setGeoLoading(true)
    setShowGeoModal(false)
  }, [])

  const handleSkipLocation = useCallback(() => {
    setShowGeoModal(false)
  }, [])

  useEffect(() => {
    if (!AMAP_KEY) {
      setLoading(false)
      setError('未配置高德地图 Key，已切换校园点位浏览模式')
      return undefined
    }
    let map = null
    setError(null)
    setLoading(true)

    AMapLoader.load({
      key: AMAP_KEY,
      version: '1.4.15',
      plugins: ['AMap.Scale', 'AMap.Marker', 'AMap.Geolocation', 'AMap.MarkerCluster'],
    })
      .then((AMap) => {
        AMapRef.current = AMap
        const isDark = document.documentElement.dataset.theme === 'dark'
        map = new AMap.Map(mapRef.current, {
          zoom: 16,
          center: campusCenter,
          mapStyle: isDark ? 'amap://styles/dark' : 'amap://styles/whitesmoke',
          resizeEnable: true,
        })
        map.addControl(new AMap.Scale())
        mapInstanceRef.current = map
        setMapReady(true)
      })
      .catch((e) => {
        console.error('高德地图加载失败:', e)
        setError('地图暂时无法加载，已切换校园点位浏览模式')
      })
      .finally(() => setLoading(false))

    return () => {
      if (map) map.destroy()
    }
  }, [])

  // Load campus heatmap, cats, nearby cats and recent sightings regardless of AMap availability
  useEffect(() => {
    let cancelled = false
    Promise.all([
      getHeatmapData({ days, limit: 100 }).catch(() => []),
      getCats().catch(() => []),
      getNearbyCats(campusCenter[1], campusCenter[0], 8).catch(() => []),
      getSightings({ limit: 5 }).catch(() => []),
    ]).then(([heatmap, cats, nearby, sightings]) => {
      if (cancelled) return
      setHeatmapPoints(Array.isArray(heatmap) ? heatmap : [])
      setAllCats(Array.isArray(cats) ? cats : [])
      setNearbyCats(Array.isArray(nearby) ? nearby : [])
      setRecentSightings(Array.isArray(sightings) ? sightings : [])
    })
    return () => { cancelled = true }
  }, [days, revision])

  useEffect(() => {
    const map = mapInstanceRef.current
    if (!map || showGeoModal || !geoLoading) return undefined

    const timer = setTimeout(() => {
      map.plugin('AMap.Geolocation', () => {
        const geolocation = new AMap.Geolocation({
          enableHighAccuracy: true,
          GeoLocationFirst: true,
          noIpLocate: 3,
          maximumAge: 0,
          timeout: 15000,
          convert: true,
          showButton: false,
          showMarker: false,
          showCircle: false,
          panToLocation: true,
          zoomToAccuracy: false,
        })
        map.addControl(geolocation)

        geolocation.getCurrentPosition((status, result) => {
          if (status === 'complete') {
            const pos = result.position
            const [gcjLng, gcjLat] = result.isConverted
              ? [pos.lng, pos.lat]
              : wgs84ToGcj02(pos.lng, pos.lat)

            const userMarkerContent = document.createElement('div')
            userMarkerContent.innerHTML = `
              <div role="img" aria-label="你的位置" title="你的位置" style="
                width: 20px; height: 20px;
                background: #0E419C;
                border: 3px solid white;
                border-radius: 50%;
                box-shadow: 0 0 0 8px rgba(14,65,156,0.2), 0 2px 8px rgba(11,51,123,0.2);
              "></div>
            `
            const userMarker = new AMap.Marker({
              position: new AMap.LngLat(gcjLng, gcjLat),
              content: userMarkerContent,
              offset: new AMap.Pixel(-10, -10),
              zIndex: 120,
            })
            map.add(userMarker)
            map.setCenter(new AMap.LngLat(gcjLng, gcjLat))
            map.setZoom(16)
          } else {
            console.error('定位失败:', result.info, result.message)
          }
          setGeoLoading(false)
        })
      })
    }, 300)

    return () => clearTimeout(timer)
  }, [showGeoModal, geoLoading])

  useEffect(() => {
    const map = mapInstanceRef.current
    const AMap = AMapRef.current
    if (!map || !AMap || !mapReady) return undefined

    const catById = new globalThis.Map<number, any>()
    for (const c of allCats) {
      if (c.id) catById.set(c.id, c)
    }

    if (clusterRef.current) {
      clusterRef.current.setMap(null)
      clusterRef.current = null
    }
    catMarkersRef.current.forEach((m) => map.remove(m))
    catMarkersRef.current = []

    const markers = []
    for (const point of heatmapPoints) {
      if (!point.latitude || !point.longitude) continue
      const cat = point.cat_id ? catById.get(point.cat_id) : null
      const catId = point.cat_id || cat?.id
      const markerContent = document.createElement('div')
      markerContent.innerHTML = `<div style="width:46px;height:52px;cursor:pointer;filter:drop-shadow(0 6px 10px rgba(11,51,123,0.28))">${catMarkerString(cat?.avatar || null, point.count)}</div>`

      const marker = new AMap.Marker({
        position: new AMap.LngLat(point.longitude, point.latitude),
        content: markerContent,
        offset: new AMap.Pixel(-23, -48),
        zIndex: 110,
      })

      const infoWindow = new AMap.InfoWindow({
        content: `<div style="padding:6px 10px;font-size:14px;font-weight:600;">${escapeHtml(point.name)}${point.count ? ` · 目击 ${point.count} 次` : ''}</div>`,
        offset: new AMap.Pixel(0, -20),
      })

      marker.on('click', () => {
        infoWindow.open(map, marker.getPosition())
        if (catId) {
          setTimeout(() => navigate(`/cats/${catId}`), 600)
        }
      })

      markers.push(marker)
      catMarkersRef.current.push(marker)
    }

    if (markers.length > 0 && AMap.MarkerCluster) {
      clusterRef.current = new AMap.MarkerCluster(map, markers, {
        gridSize: 60,
        maxZoom: 16,
      })
    } else if (markers.length > 0) {
      map.add(markers)
    }

    return () => {
      if (clusterRef.current) {
        clusterRef.current.setMap(null)
        clusterRef.current = null
      }
      catMarkersRef.current.forEach((m) => map.remove(m))
      catMarkersRef.current = []
    }
  }, [heatmapPoints, allCats, navigate, mapReady])

  const catById = new globalThis.Map<number, any>()
  for (const c of allCats) {
    if (c.id) catById.set(c.id, c)
  }
  const normalizedNearby = nearbyCats
    .map((c) => {
      const id = c.cat_id ?? c.id
      const full = id ? catById.get(id) : null
      return {
        id,
        name: c.cat_name ?? c.name ?? full?.name ?? '校园猫猫',
        avatar: c.cat_avatar ?? c.avatar ?? full?.avatar ?? null,
        color: c.color ?? full?.color ?? null,
        location: full?.location ?? c.location ?? (Number.isFinite(c.distance_km) ? `距校园中心 ${Math.round(c.distance_km * 1000)}m` : '复旦校园'),
      }
    })
    .filter((c) => Boolean(c.id))
  const sceneCats = (normalizedNearby.length > 0 ? normalizedNearby : allCats.map((c) => ({
    id: c.id,
    name: c.name,
    avatar: c.avatar,
    color: c.color,
    location: c.location || '复旦校园',
  }))).slice(0, 6)

  // Offline / no-AMap-key interactive campus points fallback
  if (error && !loading) {
    return (
      <div className="space-y-6 pb-4">
        <header className="flex flex-wrap items-end justify-between gap-4 border-b border-border pb-5">
          <div className="min-w-0 space-y-1.5">
            <div className="inline-flex items-center gap-1.5 text-xs font-semibold text-primary">
              <Compass className="h-3.5 w-3.5" aria-hidden="true" />
              <span>校园点位视图</span>
            </div>
            <h2 className="ui-title text-text">复旦校园猫猫出没点位</h2>
            <p className="text-sm text-text-secondary">{error}，以下展示已审核偶遇热度与校园常驻点。</p>
          </div>
          <div className="inline-flex gap-1 rounded-full bg-surface-2 p-1" role="group" aria-label="时间范围">
            {[
              { label: '24小时', value: 1 },
              { label: '7天', value: 7 },
              { label: '全部', value: 0 },
            ].map((opt) => (
              <button
                key={opt.value}
                type="button"
                aria-pressed={days === opt.value}
                onClick={() => setDays(opt.value)}
                className={`min-h-10 rounded-full px-3.5 text-sm font-medium transition-colors ${
                  days === opt.value
                    ? 'bg-primary text-on-primary shadow-card'
                    : 'text-text-secondary hover:text-text'
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>
        </header>

        {sceneCats.length > 0 && (
          <section aria-label="校园活跃猫咪" className="space-y-3.5">
            <div className="flex items-baseline justify-between gap-2">
              <h3 className="ui-section-title">校园活跃猫咪</h3>
              <span className="font-specimen text-xs font-medium text-text-muted">活跃点位 {heatmapPoints.length} 处</span>
            </div>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
              {sceneCats.map((c, idx) => (
                <button
                  key={`${c.id ?? 'cat'}-${idx}`}
                  type="button"
                  onClick={() => navigate('/cats/' + c.id)}
                  className="group flex items-center gap-3 rounded-2xl tactile-card p-2.5 text-left hover:border-primary/35 hover:shadow-card-hover active:scale-[0.99]"
                >
                  <div className="h-12 w-12 shrink-0 overflow-hidden rounded-xl bg-surface-2">
                    {c.avatar ? (
                      <ImageWithShimmer src={c.avatar} alt={c.name} loading="lazy" className="h-full w-full transition-transform duration-300 group-hover:scale-105" compact />
                    ) : (
                      <div className="flex h-full w-full items-center justify-center text-primary"><PawPrint className="h-5 w-5" /></div>
                    )}
                  </div>
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-semibold text-text">{c.name}</p>
                    <p className="mt-0.5 truncate text-xs text-text-secondary">{c.location || '复旦校园'}</p>
                  </div>
                </button>
              ))}
            </div>
          </section>
        )}

        <section aria-labelledby="map-hotspots-title" className={`space-y-3.5 ${sceneCats.length > 0 ? 'border-t border-border pt-6' : ''}`}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 id="map-hotspots-title" className="ui-section-title">近期偶遇点位</h3>
            <div className="flex gap-2">
              <button type="button" onClick={() => navigate('/collection')} className="btn btn-ghost min-h-10 gap-1.5 text-xs">
                <BookOpen className="h-4 w-4" aria-hidden="true" />浏览图鉴
              </button>
              <button type="button" onClick={() => navigate('/scan')} className="btn btn-primary min-h-10 gap-1.5 text-xs">
                <Camera className="h-4 w-4" aria-hidden="true" />记录偶遇
              </button>
            </div>
          </div>

          {heatmapPoints.length > 0 ? (
            <div className="grid gap-3 sm:grid-cols-2">
              {heatmapPoints.slice(0, 8).map((point, idx) => {
                const cat = point.cat_id ? catById.get(point.cat_id) : null
                return (
                  <button
                    key={`${point.cat_id ?? 'pt'}-${idx}`}
                    type="button"
                    onClick={() => point.cat_id ? navigate(`/cats/${point.cat_id}`) : navigate(`/scan?point=${encodeURIComponent(point.name || '')}`)}
                    className="group flex items-center gap-3 rounded-2xl tactile-card p-3.5 text-left hover:border-primary/35 hover:shadow-card-hover active:scale-[0.99]"
                  >
                    <div className="flex h-12 w-12 shrink-0 items-center justify-center overflow-hidden rounded-xl bg-primary-light">
                      {cat?.avatar ? (
                        <ImageWithShimmer src={cat.avatar} alt={point.name || cat.name} loading="lazy" className="h-full w-full transition-transform duration-300 group-hover:scale-105" compact />
                      ) : (
                        <PawPrint className="h-5 w-5 text-primary" aria-hidden="true" />
                      )}
                    </div>
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm font-semibold text-text">{point.name || cat?.name || '校园偶遇点'}</p>
                      <p className="mt-0.5 truncate text-xs text-text-secondary">
                        {cat?.location || (point.latitude ? `${Number(point.latitude).toFixed(4)}, ${Number(point.longitude).toFixed(4)}` : '复旦校园')}
                      </p>
                    </div>
                    {point.count != null && (
                      <span className="shrink-0 rounded-full bg-primary-light px-2.5 py-1 font-specimen text-xs font-semibold text-primary">
                        {point.count} 次
                      </span>
                    )}
                  </button>
                )
              })}
            </div>
          ) : (
            <div className="grid gap-3 sm:grid-cols-3">
              {campusLocations.map((loc) => (
                <button
                  key={loc.name}
                  type="button"
                  onClick={() => navigate(`/scan?point=${encodeURIComponent(loc.name)}&lat=${loc.latitude}&lng=${loc.longitude}`)}
                  className="group flex items-center gap-3 rounded-2xl tactile-card p-4 text-left hover:border-primary/35 hover:bg-primary-light/30 active:scale-[0.99]"
                >
                  <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-primary-light text-primary transition-colors group-hover:bg-primary group-hover:text-on-primary">
                    <MapPin className="h-5 w-5" aria-hidden="true" />
                  </span>
                  <div className="min-w-0">
                    <p className="truncate text-sm font-semibold text-text">{loc.name}</p>
                    <p className="mt-0.5 text-xs text-text-secondary">在此打卡偶遇</p>
                  </div>
                </button>
              ))}
            </div>
          )}
        </section>

        {recentSightings.length > 0 && (
          <section aria-label="最新偶遇动态" className="space-y-3 border-t border-border pt-6">
            <h3 className="ui-section-title">最近公开偶遇</h3>
            <div className="divide-y divide-border">
              {recentSightings.map((s) => (
                <div key={s.id} className="py-1 first:pt-0 last:pb-0">
                  <button
                    type="button"
                    disabled={!s.cat_id}
                    onClick={() => navigate(`/cats/${s.cat_id}`)}
                    className="flex w-full items-center gap-3 rounded-xl px-2.5 -mx-2.5 py-2.5 text-left transition-colors hover:bg-surface-2 disabled:cursor-default disabled:hover:bg-transparent"
                  >
                    <div className="h-10 w-10 shrink-0 overflow-hidden rounded-lg bg-surface-2">
                      {s.cat?.avatar || s.image_path ? (
                        <ImageWithShimmer src={s.image_path || s.cat?.avatar} alt={s.cat?.name || '偶遇'} className="h-full w-full" compact />
                      ) : (
                        <div className="flex h-full w-full items-center justify-center text-primary"><PawPrint className="h-4 w-4" /></div>
                      )}
                    </div>
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm font-semibold text-text">{s.cat?.name || s.cat_name || '校园猫猫'}</p>
                      <p className="truncate text-xs text-text-secondary">{s.location_name || s.location || '校园某处'}</p>
                    </div>
                    {s.created_at && <time className="font-specimen text-xs text-text-muted">{s.created_at.substring(5, 10)}</time>}
                  </button>
                </div>
              ))}
            </div>
          </section>
        )}
      </div>
    )
  }

  // Interactive AMap container
  return (
    <div
      className="relative isolate min-h-[380px] w-full overflow-hidden rounded-container border border-border [--map-shell-spacing:64px] md:[--map-shell-spacing:72px] lg:[--map-shell-spacing:84px]"
      style={{ height: 'calc(100dvh - var(--app-header-height, 65px) - var(--bottom-nav-height, 76px) - env(safe-area-inset-top, 0px) - env(safe-area-inset-bottom, 0px) - var(--map-shell-spacing))' }}
    >
      <div ref={mapRef} className="w-full h-full amap-container" />

      {/* Time filter & controls row */}
      <div className="absolute inset-x-3 top-3 z-40 flex flex-wrap items-start justify-between gap-2">
        <div className="flex gap-1 rounded-full bg-surface-1 p-1 shadow-e2 border border-border">
          {[
            { label: '24小时', value: 1 },
            { label: '7天', value: 7 },
            { label: '全部', value: 0 },
          ].map((opt) => (
            <button
              key={opt.value}
              type="button"
              onClick={() => setDays(opt.value)}
              className={`min-h-11 px-3 py-1 rounded-full text-sm font-medium transition-colors ${
                days === opt.value
                  ? 'bg-primary text-on-primary'
                  : 'text-text-secondary hover:bg-surface-2'
              }`}
            >
              {opt.label}
            </button>
          ))}
        </div>
        <div className="flex gap-2">
          <button
            type="button"
            onClick={() => setShowGeoModal(true)}
            className="inline-flex min-h-11 items-center gap-1.5 rounded-full border border-border bg-surface-1 px-3.5 py-1.5 text-sm font-medium text-text shadow-e2 hover:bg-primary-light hover:text-primary"
          >
            <Navigation className="h-4 w-4" aria-hidden="true" />
            定位
          </button>
          <button
            type="button"
            onClick={() => setShowMiniScene(s => !s)}
            className="min-h-11 rounded-full border border-border bg-surface-1 px-3.5 py-1.5 text-sm font-medium text-text-secondary shadow-e2 hover:text-text"
          >
            {showMiniScene ? '收起场景' : '校园场景'}
          </button>
        </div>
      </div>

      {loading && (
        <div className="absolute inset-0 flex items-center justify-center bg-surface-0/85">
          <CatSpinner size={36} />
        </div>
      )}

      {showGeoModal && !error && !loading && (
        <div className="modal-overlay absolute inset-0 z-50 flex items-center justify-center p-4" onClick={handleSkipLocation}>
          <div className="max-h-full w-full max-w-sm space-y-6 overflow-y-auto rounded-2xl border border-border bg-surface-1 p-6 text-center shadow-elevated" onClick={(e) => e.stopPropagation()}>
            <div className="w-16 h-16 mx-auto rounded-full bg-primary-light flex items-center justify-center">
              <MapPin className="w-8 h-8 text-primary" />
            </div>
            <div className="space-y-2">
              <h2 className="text-xl font-bold text-text">是否开启定位？</h2>
              <p className="text-sm text-text-secondary">允许获取位置信息，可在地图上查看您的当前位置</p>
            </div>
            <div className="flex flex-col gap-2.5">
              <button type="button" onClick={handleAllowLocation} disabled={geoLoading} className="btn btn-primary w-full">
                {geoLoading ? <div className="w-5 h-5 border-2 border-current border-t-transparent rounded-full animate-spin" /> : <Navigation className="w-5 h-5" />}
                {geoLoading ? '定位中…' : '允许定位'}
              </button>
              <button type="button" onClick={handleSkipLocation} className="btn btn-ghost w-full">暂不开启</button>
            </div>
          </div>
        </div>
      )}

      {/* Bottom sheet - nearby cats */}
      {normalizedNearby.length > 0 && (
        <div className="absolute bottom-0 left-0 right-0 z-40 bg-surface-1/95 backdrop-blur-md rounded-t-container border-t border-border shadow-e3 p-4">
          <div className="w-10 h-1 bg-border rounded-full mx-auto mb-3" />
          <h3 className="text-h3 font-bold text-text mb-3">附近猫咪</h3>
          <div className="flex gap-3 overflow-x-auto scrollbar-none -mx-4 px-4 pb-1">
            {normalizedNearby.map((cat, idx) => (
              <button key={`${cat.id ?? 'cat'}-${idx}`} type="button" onClick={() => navigate('/cats/' + cat.id)} className="flex-shrink-0 w-20 text-center space-y-1">
                <div className="w-16 h-16 rounded-2xl bg-primary-light overflow-hidden mx-auto ring-2 ring-primary/20 shadow-e2">
                  {cat.avatar ? <ImageWithShimmer src={cat.avatar} alt={cat.name} loading="lazy" className="w-full h-full" compact /> :
                    <div className="w-full h-full flex items-center justify-center"><CatMarker size={40} /></div>}
                </div>
                <p className="text-xs font-medium text-text truncate">{cat.name}</p>
                {cat.location && <p className="text-[10px] text-text-muted truncate">{cat.location}</p>}
              </button>
            ))}
          </div>
        </div>
      )}

      {showMiniScene && sceneCats.length > 0 && (
        <div className="absolute top-28 left-3 right-3 z-40 animate-fade-in sm:top-20">
          <CampusMiniScene
            cats={sceneCats.slice(0, 5).map((c, i) => ({
              id: c.id,
              name: c.name,
              avatar: c.avatar,
              color: c.color,
              x: 0.15 + (i % 3) * 0.35,
              y: 0.3 + Math.floor(i / 3) * 0.35,
            }))}
            onSelectCat={(catId) => navigate('/cats/' + catId)}
            height={240}
          />
        </div>
      )}

      <div className={`[&>div]:absolute [&>div]:w-full [&>div]:max-w-sm [&>div]:px-3 ${nearbyCats.length > 0 ? '[&>div]:bottom-44' : '[&>div]:bottom-4'}`}>
        <SightingPulse
          sightings={recentSightings.map(s => ({
            id: s.id,
            cat_id: s.cat_id,
            cat_name: s.cat?.name || '校园猫猫',
            cat_avatar: s.cat?.avatar,
            location_name: s.location_name,
            created_at: s.created_at,
          }))}
          onViewCat={(catId) => navigate('/cats/' + catId)}
        />
      </div>
    </div>
  )
}
