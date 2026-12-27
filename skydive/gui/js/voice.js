// Speech to text with Safari. It works in a normal Safari tab over https.
// Web apps on the Home Screen and in-app browsers do not get it, so there we point to
// the microphone on the iPhone keyboard instead.
const Recognition = window.SpeechRecognition ?? window.webkitSpeechRecognition;
let session = null;
let refused = false;

const standalone = () => navigator.standalone === true || matchMedia("(display-mode: standalone)").matches;

export const canListen = () => Boolean(Recognition) && isSecureContext && !standalone() && !refused;
export const listening = () => session !== null;

export function stopListening() {
  session?.stop();
}

// onText(text, final), onEnd(problem) with problem = "" | "refused" | "nothing" | "failed"
export function listen(lang, onText, onEnd) {
  let problem = "";
  let heard = false;
  const run = new Recognition();
  run.lang = lang === "de" ? "de-DE" : "en-US";
  run.interimResults = true;
  run.continuous = false;
  run.onresult = (event) => {
    heard = true;
    const text = [...event.results].map((r) => r[0].transcript).join(" ").trim();
    onText(text, event.results[event.results.length - 1].isFinal);
  };
  run.onerror = ({ error }) => {
    if (error === "not-allowed" || error === "service-not-allowed") { refused = true; problem = "refused"; }
    else if (error === "no-speech") problem = "nothing";
    else if (error !== "aborted") problem = "failed";
  };
  run.onend = () => {
    session = null;
    onEnd(problem || (heard ? "" : "nothing"));
  };
  session = run;
  try {
    run.start();
  } catch {
    session = null;
    refused = true;
    onEnd("refused");
  }
}
