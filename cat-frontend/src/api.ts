// TODO: Migrate to typed API client using types.ts
const API_BASE = '/api'

function getToken() {
  return localStorage.getItem('token')
}

function clearToken() {
  localStorage.removeItem('token')
  localStorage.removeItem('user')
}

function setToken(token: string, user?: any) {
  localStorage.setItem('token', token)
  if (user) localStorage.setItem('user', JSON.stringify(user))
}

function setStoredUser(user: any) {
  localStorage.setItem('user', JSON.stringify(user))
}

function getStoredUser() {
  try {
    return JSON.parse(localStorage.getItem('user'))
  } catch {
    return null
  }
}

function getAdminToken() {
  return localStorage.getItem('admin_token')
}

function setAdminToken(token) {
  localStorage.setItem('admin_token', token)
}

function clearAdminToken() {
  localStorage.removeItem('admin_token')
}

export const ADMIN_AUTH_EXPIRED = 'cat:admin-auth-expired'
export const USER_AUTH_EXPIRED = 'cat:user-auth-expired'
type AuthContext = 'user' | 'admin' | 'none'

export class ApiError extends Error {
  constructor(message: string, public readonly status: number, public readonly code?: string) {
    super(message)
    this.name = 'ApiError'
  }
}

function apiErrorDetail(value: unknown): { message: string; code?: string } {
  if (typeof value === 'string') return { message: value }
  if (Array.isArray(value)) return { message: value.map(item => apiErrorDetail(item).message).join('; ') }
  if (value && typeof value === 'object') {
    const detail = value as Record<string, unknown>
    return {
      message: typeof detail.message === 'string' ? detail.message : typeof detail.msg === 'string' ? detail.msg : '请求失败',
      code: typeof detail.code === 'string' ? detail.code : undefined,
    }
  }
  return { message: '请求失败' }
}

async function request(url: string, options: RequestInit = {}, auth: AuthContext = 'user'): Promise<any> {
  const token = auth === 'admin' ? getAdminToken() : auth === 'user' ? getToken() : null
  const headers: Record<string, string> = { ...(options.headers as Record<string, string>) }
  if (token) {
    headers['Authorization'] = `Bearer ${token}`
  }

  const controller = new AbortController()
  const onAbort = () => controller.abort()
  if (options.signal?.aborted) controller.abort()
  options.signal?.addEventListener('abort', onAbort, { once: true })
  const timeoutId = setTimeout(() => controller.abort(), 30000)

  try {
    const res = await fetch(`${API_BASE}${url}`, {
      ...options,
      headers,
      signal: controller.signal,
    })
    if (res.status === 401) {
      if (auth === 'admin' && getAdminToken() === token) {
        clearAdminToken()
        window.dispatchEvent(new Event(ADMIN_AUTH_EXPIRED))
      } else if (auth === 'user' && getToken() === token) {
        clearToken()
        if (token) window.dispatchEvent(new Event(USER_AUTH_EXPIRED))
      }
    }
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: '请求失败' }))
      const detail = apiErrorDetail(err.detail)
      throw new ApiError(detail.message, res.status, detail.code)
    }
    if (res.status === 204 || res.headers.get('content-length') === '0') return null
    const text = await res.text()
    if (!text) return null
    return JSON.parse(text)
  } finally {
    clearTimeout(timeoutId)
    options.signal?.removeEventListener('abort', onAbort)
  }
}

function adminRequest(url: string, options: RequestInit = {}) {
  return request(url, options, 'admin')
}

// New feature boundaries validate unknown JSON before exposing business types.
export function requestAdminData(url: string, options: RequestInit = {}): Promise<unknown> {
  return adminRequest(url, options)
}

export interface Page<T = any> { items: T[]; total: number; has_more: boolean }

async function requestPage(url: string, params: Record<string, any> = {}): Promise<Page> {
  const { page, ...query } = params
  if (page !== undefined) query.skip = (Math.max(1, Number(page)) - 1) * (query.limit || 20)
  const qs = new URLSearchParams(query).toString()
  const result = await request(`${url}${qs ? '?' + qs : ''}`)
  if (!result || !Array.isArray(result.items)) throw new Error('列表返回格式错误')
  return result
}

export function getPostsPage(params = {}) { return requestPage('/posts', params) }
export function getSightingsPage(params = {}) { return requestPage('/sightings', params) }

export async function getAdminSightings(params = {}) {
  const query = new URLSearchParams({ status: 'all', ...params }).toString()
  const result: Page = await adminRequest(`/sightings?${query}`)
  if (!result || !Array.isArray(result.items)) throw new Error('列表返回格式错误')
  return result.items
}

export function reviewSighting(id: number, action: 'approve' | 'reject') {
  return adminRequest(`/admin/sightings/${id}/review`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ action }),
  })
}

// Auth
export function register(data) {
  return request('/auth/register', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  })
}

export function login(data) {
  return request('/auth/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  })
}

export function getMe() {
  return request('/auth/me')
}

export { getToken, setToken, clearToken, getStoredUser, setStoredUser, getAdminToken, setAdminToken, clearAdminToken }

export function adminLogin(password) {
  return request('/admin/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ password }),
  }, 'none').then((res) => {
    setAdminToken(res.token)
    return res
  })
}

export function getAdminMe() {
  return adminRequest('/admin/me')
}

export function getAdminDashboard() {
  return adminRequest('/admin/dashboard')
}

export function getRouteRecommendations(params = {}) {
  const qs = new URLSearchParams(params).toString()
  return request(`/routes/recommendations${qs ? '?' + qs : ''}`)
}

export function getSystemHealth(params = {}) {
  const qs = new URLSearchParams(params).toString()
  return request(`/system/health${qs ? '?' + qs : ''}`)
}

export function getCats(params = {}) {
  return requestPage('/cats', params).then(result => result.items)
}

export function getCat(catId) {
  return request(`/cats/${catId}`)
}

export function createCat(data) {
  return adminRequest('/cats', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  })
}

export function updateCat(catId, data) {
  return adminRequest(`/cats/${catId}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  })
}

export function deleteCat(catId) {
  return adminRequest(`/cats/${catId}`, { method: 'DELETE' })
}

export function uploadCatImage(catId, file) {
  const form = new FormData()
  form.append('file', file)
  return adminRequest(`/cats/${catId}/images`, { method: 'POST', body: form })
}

export function recognize(file) {
  const form = new FormData()
  form.append('file', file)
  return request('/recognize', { method: 'POST', body: form })
}

export interface CreateSightingInput {
  catId: number | string
  location?: string
  confidence?: number
  file?: File
  activity_type?: string
  weather?: string
  mood?: string
  latitude?: number
  longitude?: number
  client_request_id?: string
}

export function createSighting({ catId, location, confidence, file, activity_type, weather, mood, latitude, longitude, client_request_id }: CreateSightingInput): Promise<import('./types').Sighting> {
  const form = new FormData()
  form.append('cat_id', String(catId))
  if (location) form.append('location', location)
  if (confidence !== undefined) form.append('confidence', String(confidence))
  if (file) form.append('file', file)
  if (activity_type) form.append('activity_type', activity_type)
  if (weather) form.append('weather', weather)
  if (mood) form.append('mood', mood)
  if (latitude !== undefined) form.append('latitude', String(latitude))
  if (longitude !== undefined) form.append('longitude', String(longitude))
  if (client_request_id) form.append('client_request_id', client_request_id)
  return request('/sightings', { method: 'POST', body: form })
}

export function getSightings(params = {}) {
  return requestPage('/sightings', params).then(result => result.items)
}

export function getSighting(sightingId) {
  return request(`/sightings/${sightingId}`)
}

export function confirmSighting(id) {
  return request(`/sightings/${id}/confirm`, { method: 'POST' })
}

export function voteSighting(id, catId) {
  return request(`/sightings/${id}/vote`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ cat_id: catId }),
  })
}

export function getUserProfile() {
  return request('/user/profile')
}

export function updateUserProfile(data) {
  return request('/user/profile', {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  })
}

export function uploadUserAvatar(file) {
  const form = new FormData()
  form.append('file', file)
  return request('/user/profile/avatar', { method: 'POST', body: form })
}

export function getDiscoveries(params = {}) {
  const qs = new URLSearchParams(params).toString()
  return request(`/discoveries${qs ? '?' + qs : ''}`)
}

export function createDiscovery(data) {
  const form = new FormData()
  if (data.file) form.append('file', data.file)
  if (data.locationName) form.append('location_name', data.locationName)
  if (data.latitude !== undefined) form.append('latitude', String(data.latitude))
  if (data.longitude !== undefined) form.append('longitude', String(data.longitude))
  if (data.note) form.append('note', data.note)
  return request('/discoveries', { method: 'POST', body: form })
}

export function reviewDiscovery(id, data) {
  return request(`/discoveries/${id}/review`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  })
}

export function getGalleryImages(params = {}) {
  return requestPage('/gallery', params)
}

export function getPosts(params = {}) {
  return requestPage('/posts', params).then(result => result.items)
}

export function getPost(postId) {
  return request(`/posts/${postId}`)
}

export function createPost(data) {
  // FormData 不需要手动设置 Content-Type（浏览器自动加 boundary）
  return request('/posts', {
    method: 'POST',
    body: data,
  })
}

export function deletePost(postId) {
  return request(`/posts/${postId}`, { method: 'DELETE' })
}

export function likePost(postId) {
  return request(`/posts/${postId}/like`, { method: 'POST' })
}

export function getPostComments(postId) {
  return request(`/posts/${postId}/comments`)
}

export function createComment(postId, data) {
  return request(`/posts/${postId}/comments`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  })
}

export function reportPost(postId, data) {
  return request(`/posts/${postId}/report`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  })
}

export function getReports(params = {}) {
  const qs = new URLSearchParams(params).toString()
  return adminRequest(`/posts/reports${qs ? '?' + qs : ''}`)
}

export function handleReport(reportId, action) {
  return adminRequest(`/posts/reports/${reportId}/handle`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ action }),
  })
}

export function getHeatmapData(params = {}) {
  const qs = new URLSearchParams(params).toString()
  return request(`/map/heatmap${qs ? '?' + qs : ''}`).then(r => r.items ?? r)
}

export function getNearbyCats(lat: number, lng: number, n = 8) {
  const params = new URLSearchParams()
  if (lat != null) params.set('lat', String(lat))
  if (lng != null) params.set('lng', String(lng))
  params.set('radius_km', '2')
  params.set('limit', String(n))
  return request(`/cats/nearby?${params.toString()}`)
}

export function identifyCat(file: File): Promise<import('./types').RecognizeResult> {
  return recognize(file)
}

export function getBadges() {
  return request('/user/badges')
}

export function getHealthRecords(catId, params = {}) {
  const qs = new URLSearchParams(params).toString()
  return request(`/cats/${catId}/health${qs ? '?' + qs : ''}`)
}

export function createHealthRecord(catId, data) {
  return adminRequest(`/cats/${catId}/health`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  })
}

export function deleteHealthRecord(catId, recordId) {
  return adminRequest(`/cats/${catId}/health/${recordId}`, { method: 'DELETE' })
}

export function getFeedingPoints(params = {}) {
  const qs = new URLSearchParams(params).toString()
  return request(`/feeding/points${qs ? '?' + qs : ''}`)
}

export function createFeedingPoint(data) {
  return adminRequest('/feeding/points', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  })
}

export function deleteFeedingPoint(pointId) {
  return adminRequest(`/feeding/points/${pointId}`, { method: 'DELETE' })
}

export function getFeedingCheckIns(params = {}) {
  const qs = new URLSearchParams(params).toString()
  return request(`/feeding/check-ins${qs ? '?' + qs : ''}`)
}

export function createFeedingCheckIn(pointId, data) {
  return request(`/feeding/points/${pointId}/check-in`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  })
}

export function getNotifications(params = {}) {
  const qs = new URLSearchParams(params).toString()
  return request(`/notifications${qs ? '?' + qs : ''}`)
}

export function markNotificationRead(id) {
  return request(`/notifications/${id}/read`, { method: 'POST' })
}

export function markAllNotificationsRead() {
  return request('/notifications/read-all', { method: 'POST' })
}

export function getWeeklyReport() {
  return request('/user/weekly-report')
}

export function getWrapped() {
  return request('/users/me/wrapped')
}

export function getVisitedLocations() {
  return request('/users/me/visited-locations')
}

export function followCat(catId) {
  return request(`/user/follows/${catId}`, { method: 'POST' })
}
export function unfollowCat(catId) {
  return request(`/user/follows/${catId}`, { method: 'DELETE' })
}
export function checkFollow(catId) {
  return request(`/user/follows/${catId}`)
}
export function getFollowedCats() {
  return request('/user/follows')
}

export function getLeaderboard(category = 'overall') {
  const qs = category && category !== 'overall' ? `?category=${encodeURIComponent(category)}` : ''
  return request(`/leaderboard${qs}`)
}

export function getDailyQuest() {
  return request('/users/me/daily-quest')
}

export function getMyStats() {
  return request('/users/me')
}

export function pollVote(postId, optionIndex) {
  return request(`/posts/${postId}/poll-vote`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ option_index: optionIndex }),
  })
}

export function acceptAnswer(postId, commentId) {
  return request(`/posts/${postId}/accept-answer`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ comment_id: commentId }),
  })
}

export function getDailyCapsule() {
  return request('/daily-capsule')
}

export function getDailyGacha() {
  return request('/gacha/today')
}

export function drawDailyGacha() {
  return request('/gacha/draw', { method: 'POST' })
}

export function getContributionTitles() {
  return request('/users/me/titles')
}

export function getRouteStory(params: { time_slot?: string; limit?: number; days?: number } = {}) {
  const qs = new URLSearchParams()
  if (params.time_slot) qs.set('time_slot', params.time_slot)
  if (params.limit) qs.set('limit', String(params.limit))
  if (params.days) qs.set('days', String(params.days))
  const q = qs.toString()
  return request(`/routes/story${q ? `?${q}` : ''}`)
}

export function claimDailyCapsule() {
  return request('/daily-capsule/claim', { method: 'POST' })
}

export function getCollectibles() {
  return request('/users/me/collectibles')
}

export function routeCheckIn(body: { time_slot: string; stop_name: string; cat_id?: number; route_limit?: number }) {
  return request('/routes/story/check-in', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
}

export function getRouteProgress(time_slot = 'anytime', route_limit?: number) {
  const params = new URLSearchParams({ time_slot })
  if (route_limit) params.set('route_limit', String(route_limit))
  return request(`/routes/story/progress?${params.toString()}`)
}

export function askCatIntel(message: string, context: Record<string, unknown> = {}) {
  return request('/agents/cat-intel/messages', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message, context }),
  })
}

export function getEncounteredCatIds(): Promise<number[]> { return request('/users/me/encountered-cats') }
