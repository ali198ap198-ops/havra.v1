import { useState } from "react";
import { APP_NAME } from "../shared/appName";
import film from "./film/havra-film.mp4";
import poster from "./film/havra-film.jpg";

// The film about how the app works, for every role. It has text and no
// sound. Nothing is fetched until someone presses play, and it is not kept
// for use offline (build/serviceWorker.ts), since it is 12 MB.
function HelpFilm() {
  const [failed, setFailed] = useState(false);
  return (
    <figure className="help-film">
      <video
        src={film}
        poster={poster}
        controls
        playsInline
        preload="none"
        width={1920}
        height={1080}
        aria-label={`Film: så fungerar ${APP_NAME}`}
        onError={() => setFailed(true)}
        onPlaying={() => setFailed(false)}
      />
      <figcaption role={failed ? "alert" : undefined}>
        {failed
          ? "Filmen gick inte att spela. Den behöver internet. Stegen här under fungerar ändå."
          : "Se steg för steg hur du läser in lagret, gör ett jobb, beställer varor och räknar en hylla. Drygt 3 minuter, med text och utan ljud."}
      </figcaption>
    </figure>
  );
}

export default HelpFilm;
