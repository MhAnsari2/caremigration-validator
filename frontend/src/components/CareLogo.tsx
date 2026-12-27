function CareLogo() {
  return (
    <div className="brand care-logo">
      <span className="care-logo__mark" aria-hidden="true">
        <svg viewBox="0 0 48 48" fill="none">
          <path
            className="care-logo__shield"
            d="M24 4.5 39 10v11.2c0 10.1-6 17.9-15 22.3-9-4.4-15-12.2-15-22.3V10l15-5.5Z"
          />
          <path className="care-logo__cross" d="M15.5 15.5h5v-5h7v5h5v7h-5v4.1h-7v-4.1h-5v-7Z" />
          <path className="care-logo__route" d="M16 33h7.5c4.8 0 5.1-4.9 9.5-4.9h2" />
          <path className="care-logo__check" d="m29.5 32.8 3.2 3.2 6.1-7.1" />
          <circle className="care-logo__node" cx="15.5" cy="33" r="2.2" />
        </svg>
      </span>
      <span className="care-logo__type">
        <strong>Care</strong>Migration
      </span>
    </div>
  )
}

export default CareLogo
