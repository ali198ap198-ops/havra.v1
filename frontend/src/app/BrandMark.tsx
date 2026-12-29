import { APP_NAME } from "../shared/appName";
import logo from "./logo.svg";

// Havra's logo: the name with an H that is a storage shelf, and parcels on the
// letters. It is drawn for a dark ground (the menu and the sign-in page). The
// name is part of the picture, so a new APP_NAME needs a new logo.svg. The
// browser tab and the phone's home screen show only the H (public/favicon.svg
// and public/icons).
function BrandMark({ height = 38 }: { height?: number }) {
  // The width is given too, so nothing moves when the picture arrives.
  return <img className="brand-mark" src={logo} width={Math.round((height * 148.03) / 52.64)} height={height} alt={APP_NAME} />;
}

export default BrandMark;
