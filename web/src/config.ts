/** Base URL for the FlowGenix FastAPI server (no trailing slash). */
export const API_BASE =
  (import.meta.env.VITE_FLOWGENIX_API as string | undefined)?.replace(/\/$/, '') ||
  'http://127.0.0.1:8000'
