export interface ChatFileRef {
  file_id: string
  filename: string
  size?: number
  role?: 'upload' | 'result'
}
