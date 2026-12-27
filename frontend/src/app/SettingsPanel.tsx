import { useEffect, useRef, useState } from "react";
import { X } from "lucide-react";
import { SIZE_MAX, SIZE_MIN, SIZE_PRESETS, applySize, readSize } from "../design/size";

// "Inställningar": how big everything is on this computer. The app changes
// behind the panel while the slider is dragged.
function SettingsPanel({ onClose }: { onClose: () => void }) {
  const [size, setSize] = useState(() => readSize());
  const sliderRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    sliderRef.current?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const change = (next: number) => {
    applySize(next);
    setSize(next);
  };

  return (
    <div className="help-backdrop settings-backdrop" onClick={onClose}>
      <div
        className="help-panel settings-panel"
        role="dialog"
        aria-modal="true"
        aria-labelledby="settings-title"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="help-head">
          <h2 id="settings-title">Inställningar</h2>
          <button type="button" className="icon-button" aria-label="Stäng" onClick={onClose}>
            <X size={20} aria-hidden="true" />
          </button>
        </div>

        <h3>Storlek</h3>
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
            ref={sliderRef}
            type="range"
            min={SIZE_MIN}
            max={SIZE_MAX}
            value={size}
            aria-valuetext={`${size} procent`}
            onChange={(event) => change(Number(event.target.value))}
          />
          <span className="size-ends" aria-hidden="true">
            <span>Mindre</span>
            <span>Större</span>
          </span>
        </label>
        <p className="muted">Sparas på den här datorn. Telefonen har alltid stora knappar.</p>
      </div>
    </div>
  );
}

export default SettingsPanel;
