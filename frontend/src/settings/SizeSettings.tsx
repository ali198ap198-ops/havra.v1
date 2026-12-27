import { useEffect, useState } from "react";
import { SIZE_MAX, SIZE_MIN, SIZE_PRESETS, applySize, holdFrame, readSize } from "../design/size";

// How big everything is on this computer. The app changes while the slider
// is dragged.
function SizeSettings() {
  const [size, setSize] = useState(() => readSize());
  const change = (next: number) => {
    applySize(next);
    setSize(next);
  };

  // Let go outside the slider, or the page left while dragging.
  useEffect(() => {
    const release = () => holdFrame(false);
    window.addEventListener("pointerup", release);
    window.addEventListener("pointercancel", release);
    return () => {
      window.removeEventListener("pointerup", release);
      window.removeEventListener("pointercancel", release);
      release();
    };
  }, []);

  return (
    <section className="job-card size-card">
      <h2>Storlek</h2>
      <div className="segmented" role="radiogroup" aria-label="Storlek">
        {SIZE_PRESETS.map((preset) => (
          <label key={preset.label} className={size === preset.size ? "selected" : ""}>
            <input type="radio" name="size" checked={size === preset.size} onChange={() => change(preset.size)} />
            {preset.label}
          </label>
        ))}
      </div>
      <label className="size-slider">
        <span>
          Dra för att välja själv <output>{size} %</output>
        </span>
        <input
          type="range"
          min={SIZE_MIN}
          max={SIZE_MAX}
          value={size}
          aria-valuetext={`${size} procent`}
          onPointerDown={() => holdFrame(true)}
          onChange={(event) => change(Number(event.target.value))}
        />
        <span className="size-ends" aria-hidden="true">
          <span>Mindre</span>
          <span>Större</span>
        </span>
      </label>
      <p className="job-note">Sparas på den här datorn. Telefonen har alltid stora knappar.</p>
    </section>
  );
}

export default SizeSettings;
