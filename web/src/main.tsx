import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import { Fallen } from "./bits";
import "./styles.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Fallen>
      <App />
    </Fallen>
  </StrictMode>,
);
