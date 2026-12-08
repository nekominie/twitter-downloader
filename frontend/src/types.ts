export interface AuthStatus {
  authenticated: boolean
  username: string
}

export interface CookiesStatus {
  configured: boolean
  has_auth_token: boolean
  has_ct0: boolean
  cookie_count: number
  updated_at: string | null
}

export interface SystemInfo {
  ytdlp_version: string
  ffmpeg_available: boolean
  cookies: CookiesStatus
}

export interface VideoQuality {
  id: string
  label: string
  resolution: string
  format_selector: string
  filesize_approx: number | null
  is_audio_only: boolean
}

export interface TweetVideoItem {
  index: number
  video_id: string
  thumbnail: string | null
  duration: number | null
  qualities: VideoQuality[]
}

export interface TweetExtractResult {
  tweet_id: string
  normalized_url: string
  author_name: string
  author_handle: string
  text: string
  used_cookies: boolean
  video_count: number
  videos: TweetVideoItem[]
}

export interface DownloadJobState {
  job_id: string
  status: 'queued' | 'downloading' | 'processing' | 'ready' | 'error'
  progress: number
  speed_text: string
  eta_seconds: number | null
  error_message: string | null
  filename: string | null
  file_size: number | null
}
