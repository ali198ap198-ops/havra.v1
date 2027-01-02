import { useState } from "react";
import { APP_NAME } from "../shared/appName";
import { browserStorage } from "../shared/storage";
import { FILM_LANGUAGES, FILM_TEXTS, readFilmLanguage, saveFilmLanguage, type FilmLanguage } from "./helpFilms";
import filmEn from "./film/havra-film-en.mp4";
import posterEn from "./film/havra-film-en.jpg";
import filmSv from "./film/havra-film-sv.mp4";
import posterSv from "./film/havra-film-sv.jpg";

const FILMS: Record<FilmLanguage, { film: string; poster: string }> = {
  sv: { film: filmSv, poster: posterSv },
  en: { film: filmEn, poster: posterEn },
};

// The film about how the app works, for every role, with voice and text, in
// Swedish or English. Only the chosen one is fetched, and not until someone
// presses play. It is too large to keep for use offline
// (build/serviceWorker.ts).
function HelpFilm() {
  const [language, setLanguage] = useState(() => readFilmLanguage(browserStorage()));
  const [failed, setFailed] = useState(false);
  const texts = FILM_TEXTS[language];

  const choose = (next: FilmLanguage) => {
    saveFilmLanguage(browserStorage(), next);
    setLanguage(next);
    setFailed(false);
  };

  return (
    <figure className="help-film">
      <div className="segmented" role="radiogroup" aria-label="Filmens språk">
        {FILM_LANGUAGES.map((option) => (
          <label key={option} lang={option} className={language === option ? "selected" : undefined}>
            <input type="radio" name="film-language" value={option} checked={language === option} onChange={() => choose(option)} />
            {FILM_TEXTS[option].name}
          </label>
        ))}
      </div>
      {/* A new player for each language, so the last film stops. */}
      <video
        key={language}
        src={FILMS[language].film}
        poster={FILMS[language].poster}
        controls
        playsInline
        preload="none"
        width={1920}
        height={1080}
        aria-label={`Film: så fungerar ${APP_NAME}`}
        onError={() => setFailed(true)}
        onPlaying={() => setFailed(false)}
      />
      <figcaption lang={language} role={failed ? "alert" : undefined}>
        {failed ? texts.failed : texts.about}
      </figcaption>
    </figure>
  );
}

export default HelpFilm;
