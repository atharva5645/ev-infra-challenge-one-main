export default function BrandMark({ className = '' }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 32 32" fill="none" aria-hidden="true">
      <rect x=".75" y=".75" width="30.5" height="30.5" rx="3.25" stroke="currentColor" strokeWidth="1.5" />
      <path d="M17.5 6 9.5 17.5h6l-1 8.5 8-11.5h-6L17.5 6Z" fill="currentColor" />
    </svg>
  )
}
