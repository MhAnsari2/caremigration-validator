/**
 * The artwork is decorative; the surrounding region names it.
 */
function HistoryIllustration() {
  return (
    <svg className="history-route" viewBox="0 0 530 400" fill="none" aria-hidden="true">
      <defs>
        <linearGradient id="route-surface" x1="36" y1="30" x2="480" y2="370">
          <stop stopColor="#ffffff" />
          <stop offset="1" stopColor="#d8eee6" />
        </linearGradient>
        <linearGradient id="route-line" x1="66" y1="298" x2="451" y2="102">
          <stop stopColor="#efa968" />
          <stop offset=".48" stopColor="#50a28d" />
          <stop offset="1" stopColor="#087067" />
        </linearGradient>
        <filter id="route-shadow" x="-30%" y="-30%" width="160%" height="160%">
          <feDropShadow dx="0" dy="16" stdDeviation="14" floodColor="#173f3b" floodOpacity=".16" />
        </filter>
      </defs>
      <path d="M65 300C146 307 157 212 236 216s102-93 208-105" stroke="#d8e9e3" strokeWidth="24" strokeLinecap="round" />
      <path
        d="M65 300C146 307 157 212 236 216s102-93 208-105"
        stroke="url(#route-line)"
        strokeWidth="5"
        strokeLinecap="round"
        strokeDasharray="2 13"
      />
      <g filter="url(#route-shadow)">
        <rect x="31" y="250" width="122" height="104" rx="24" fill="url(#route-surface)" />
        <path d="M65 285h54M65 302h42M65 319h48" stroke="#27645c" strokeWidth="7" strokeLinecap="round" />
        <circle cx="46" cy="265" r="7" fill="#efa968" />
      </g>
      <g filter="url(#route-shadow)">
        <circle cx="246" cy="214" r="54" fill="#fff" />
        <circle cx="246" cy="214" r="38" fill="#e9f5ef" />
        <path d="M228 214l12 12 25-29" stroke="#087067" strokeWidth="7" strokeLinecap="round" strokeLinejoin="round" />
      </g>
      <g filter="url(#route-shadow)">
        <rect x="369" y="52" width="126" height="119" rx="28" fill="#0d625b" />
        <ellipse cx="432" cy="90" rx="31" ry="12" stroke="#bde4d8" strokeWidth="5" />
        <path d="M401 90v39c0 16 62 16 62 0V90M401 110c0 16 62 16 62 0" stroke="#bde4d8" strokeWidth="5" />
        <circle cx="475" cy="69" r="12" fill="#f5b577" />
      </g>
      <g className="history-visual__pill">
        <rect x="116" y="113" width="134" height="42" rx="21" fill="#fff" />
        <circle cx="139" cy="134" r="7" fill="#f5b577" />
        <text x="155" y="139">Source checked</text>
      </g>
      <g className="history-visual__pill">
        <rect x="286" y="273" width="160" height="42" rx="21" fill="#fff" />
        <circle cx="309" cy="294" r="7" fill="#58a890" />
        <text x="325" y="299">Count reconciled</text>
      </g>
      <circle cx="81" cy="99" r="7" fill="#8dc9b6" />
      <circle cx="310" cy="83" r="5" fill="#efa968" />
      <path d="M69 157c25-28 47-37 69-26" stroke="#8dc9b6" strokeWidth="2" strokeLinecap="round" />
    </svg>
  )
}

export default HistoryIllustration
