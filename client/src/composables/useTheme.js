import { ref, computed } from 'vue'

// localStorage key for the user's explicit choice. Must match the inline
// script in client/index.html, which applies the theme before the app mounts.
export const THEME_STORAGE_KEY = 'app-theme'

const readStoredTheme = () => {
  try {
    const value = localStorage.getItem(THEME_STORAGE_KEY)
    return value === 'light' || value === 'dark' ? value : null
  } catch {
    // Storage can be unavailable (private mode, blocked site data)
    return null
  }
}

const mediaQuery = typeof window !== 'undefined' && window.matchMedia
  ? window.matchMedia('(prefers-color-scheme: dark)')
  : null

// Module-level state so every caller shares one theme.
// `preference` is null until the user picks a theme; until then we follow the OS.
const preference = ref(readStoredTheme())
const systemPrefersDark = ref(mediaQuery ? mediaQuery.matches : false)

const theme = computed(() => preference.value || (systemPrefersDark.value ? 'dark' : 'light'))

const applyTheme = () => {
  document.documentElement.setAttribute('data-theme', theme.value)
}

// Track OS changes live; only affects the UI while no explicit choice is stored
if (mediaQuery) {
  mediaQuery.addEventListener('change', (event) => {
    systemPrefersDark.value = event.matches
    applyTheme()
  })
}

export function useTheme() {
  const setTheme = (value) => {
    preference.value = value
    try {
      localStorage.setItem(THEME_STORAGE_KEY, value)
    } catch {
      // Ignore: the choice still applies for this page session
    }
    applyTheme()
  }

  const toggleTheme = () => {
    setTheme(theme.value === 'dark' ? 'light' : 'dark')
  }

  return {
    theme,
    isDark: computed(() => theme.value === 'dark'),
    setTheme,
    toggleTheme
  }
}
