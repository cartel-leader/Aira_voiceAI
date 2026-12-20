import { useEffect, useRef } from 'react'

// A family of closed, rippling curves. Animation reflects call state, not mic data.
export function Orb({ active }: { active: boolean }) {
  const canvas = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const g = canvas.current!.getContext('2d')!
    const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches
    let id = 0, previous = -100
    const color = g.createLinearGradient(85, 70, 450, 440)
    color.addColorStop(0, '#09d7ac')
    color.addColorStop(.5, '#00a8c3')
    color.addColorStop(1, '#7053e8')
    const wave = (time: number) => {
      if (!reduced) id = requestAnimationFrame(wave)
      if (time - previous < 50) return
      previous = time
      const t = reduced ? .4 : time * (active ? .002 : .00048)
      g.clearRect(0, 0, 540, 540)
      g.strokeStyle = color
      g.lineWidth = 1.35
      for (let i = 0; i <= 90; i++) {
        const v = i / 90
        g.globalAlpha = .27 + .32 * Math.pow(Math.cos(v * Math.PI * 2), 2)
        g.beginPath()
        for (let j = 0; j <= 160; j++) {
          const a = j * Math.PI / 80
          const r = 187 + 26 * Math.sin(a * 3 + t + 4.3*v) + 15 * Math.cos(a * 2 - t - 5*v)
            + (active ? 20 : 8) * Math.sin(5*a - 2*t + 4*v)
          const x = 270 + r * Math.cos(a) + 35 * Math.sin(5*v + t) * Math.sin(a)
          const y = 270 + r * Math.sin(a) * (.52 + .48*Math.cos(v*Math.PI)) + 48*Math.sin(a*2 + v*3 + t)
          g.lineTo(x,y)
        }
        g.closePath()
        g.stroke()
      }
    }
    wave(0)
    return () => cancelAnimationFrame(id)
  }, [active])
  return <div className="orb" aria-hidden="true"><canvas ref={canvas} height="540" width="540"/></div>
}
