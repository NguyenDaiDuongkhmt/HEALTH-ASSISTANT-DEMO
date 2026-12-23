// Logo OCEAN: cá voi trắng, đặt trong ô màu .logo / .avatar / .welcome-icon
export default function WhaleMark() {
  return (
    <svg className="whale-mark" viewBox="2 4 46 38" aria-hidden="true">
      <path
        fill="currentColor"
        d="M6 28C6 20 13 15.5 21 15.5C29 15.5 33 20 36 23C37.5 24.5 38.8 23.5 38.8 21.5C36.5 21 34.5 19 34 16C36.8 15.6 39 16.5 40.3 18.5C41.2 16.2 43 15 45.5 15C45.3 18 44 20.3 42 21.5C42.5 30 35 37 23 37C12.5 37 6 34 6 28Z"
      />
      <path fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" d="M18 12C18 9.5 16.5 8 14 8M18 12C18 9.5 19.5 8 22 8" />
      <path fill="none" stroke="var(--brand)" strokeWidth="1.8" strokeLinecap="round" d="M6.5 29.5C11 32 17 32 21.5 30" />
      <circle cx="14" cy="25" r="1.7" fill="var(--brand)" />
    </svg>
  )
}
