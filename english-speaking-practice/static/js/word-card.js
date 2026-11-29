(() => {
  "use strict";

  const sheet = document.querySelector("[data-word-sheet]");
  if (!sheet) {
    return;
  }

  const panel = sheet.querySelector("[data-word-sheet-panel]");
  const scroll = sheet.querySelector("[data-word-sheet-scroll]");
  const closeButton = sheet.querySelector("[data-word-sheet-close]");
  const wordElement = sheet.querySelector("[data-word-sheet-word]");
  const ipaElement = sheet.querySelector("[data-word-sheet-ipa]");
  const accentBadge = sheet.querySelector("[data-word-sheet-accent]");
  const sensesElement = sheet.querySelector("[data-word-sheet-senses]");
  const syllablesSection = sheet.querySelector("[data-word-sheet-syllables]");
  const writtenSyllables = sheet.querySelector("[data-word-sheet-written-syllables]");
  const writtenHead = sheet.querySelector("[data-word-sheet-written-head]");
  const phoneticHead = sheet.querySelector("[data-word-sheet-phonetic-head]");
  const syllableList = sheet.querySelector("[data-word-sheet-syllable-list]");
  const syllableAll = sheet.querySelector("[data-word-sheet-syllable-all]");
  const phonemeTiles = sheet.querySelector("[data-word-sheet-phoneme-tiles]");
  const phonemeHead = sheet.querySelector(".word-sheet-phoneme-head");
  const naturalButton = sheet.querySelector("[data-word-sheet-natural]");
  const sequenceButton = sheet.querySelector("[data-word-sheet-syllable-sequence]");
  const statusElement = sheet.querySelector("[data-word-sheet-status]");
  const audio = sheet.querySelector("[data-word-sheet-audio]");
  const playButton = sheet.querySelector("[data-word-sheet-play]");
  const loopButton = sheet.querySelector("[data-word-sheet-loop]");
  const assessWrap = sheet.querySelector("[data-word-sheet-assess]");
  const assessButton = sheet.querySelector("[data-assess-button]");
  const assessResult = sheet.querySelector("[data-word-sheet-assess-result]");
  const dragHandle = sheet.querySelector("[data-word-sheet-drag]");

  if (
    !panel ||
    !scroll ||
    !wordElement ||
    !ipaElement ||
    !sensesElement ||
    !statusElement ||
    !audio ||
    !playButton ||
    !loopButton
  ) {
    return;
  }

  const SILENT_WAV =
    "data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEAESsAACJWAAACABAAZGF0YQAAAAA=";

  let activeButton = null;
  let activeCard = null;
  let lastTrigger = null;
  let requestId = 0;
  let audioRequestId = 0;
  let naturalRunId = 0;
  let naturalTimers = [];
  let phonemeTileElements = [];
  let syllableChipElements = [];
  let syllableButtonElements = [];
  let loop = false;
  let primed = false;
  let dragStartY = 0;
  let dragging = false;

  function getCookie(name) {
    if (window.FamilyAudio && window.FamilyAudio.getCookie) {
      return window.FamilyAudio.getCookie(name);
    }
    const encoded = name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const match = document.cookie.match(
      new RegExp(`(?:^|; )${encoded}=([^;]*)`),
    );
    return match ? decodeURIComponent(match[1]) : "";
  }

  function setStatus(message, kind = "") {
    statusElement.textContent = message || "";
    if (kind) {
      statusElement.dataset.kind = kind;
    } else {
      delete statusElement.dataset.kind;
    }
  }

  function setWordHighlight(button, active) {
    if (!button) {
      return;
    }
    button.classList.toggle("is-active-word", active);
    button.setAttribute("aria-expanded", active ? "true" : "false");
  }

  function stopAudio() {
    audioRequestId += 1;
    try {
      audio.pause();
    } catch (_error) {
      // Ignore pause failures.
    }
    audio.loop = false;
    audio.removeAttribute("src");
    audio.load();
  }

  function setLoop(next) {
    loop = Boolean(next);
    loopButton.setAttribute("aria-pressed", loop ? "true" : "false");
    audio.loop = loop;
  }

  function primeAudio() {
    if (primed) {
      return;
    }
    primed = true;
    audio.src = SILENT_WAV;
    audio.volume = 0;
    const attempt = audio.play();
    if (attempt && typeof attempt.catch === "function") {
      attempt.catch(() => {
        // The explicit play button remains as a fallback.
      });
    }
    window.setTimeout(() => {
      if (audio.src === SILENT_WAV) {
        audio.volume = 1;
      }
    }, 400);
  }

  async function postJson(url) {
    const csrfToken = getCookie("csrftoken");
    if (!csrfToken) {
      throw new Error("页面安全令牌缺失，请刷新页面后重试。");
    }
    const response = await fetch(url, {
      method: "POST",
      credentials: "same-origin",
      headers: {
        "X-CSRFToken": csrfToken,
        "X-Requested-With": "fetch",
      },
    });
    if (response.redirected && response.url.includes("/accounts/login/")) {
      throw new Error("登录已过期，请刷新页面并重新登录。");
    }
    let payload = null;
    const contentType = response.headers.get("content-type") || "";
    if (contentType.includes("application/json")) {
      try {
        payload = await response.json();
      } catch (_error) {
        payload = null;
      }
    }
    if (!response.ok) {
      throw new Error(
        payload && payload.error ? payload.error : "请求失败，请稍后重试。",
      );
    }
    if (!payload || !payload.ok) {
      throw new Error("单词信息加载失败，请刷新页面后重试。");
    }
    return payload;
  }

  async function playUrl(
    url,
    { autoplay = true, message = "", rate = 1 } = {},
  ) {
    const request = ++audioRequestId;
    audio.pause();
    audio.loop = loop;
    audio.preservesPitch = true;
    audio.webkitPreservesPitch = true;
    audio.src = url;
    audio.volume = 1;
    audio.load();
    audio.preservesPitch = true;
    audio.webkitPreservesPitch = true;
    audio.playbackRate = rate;
    if (message) {
      setStatus(message);
    }
    try {
      await audio.play();
      if (request === audioRequestId) {
        setStatus("");
      }
    } catch (_error) {
      // Autoplay may be blocked; the visible play button is the fallback.
      if (request === audioRequestId) {
        setStatus("");
      }
    }
  }

  const wordAudioCache = new Map();

  function prefetchWordAudio(url) {
    if (!url) {
      return Promise.resolve("");
    }
    const cached = wordAudioCache.get(url);
    if (cached) {
      return cached.promise;
    }
    const entry = { promise: null, audioUrl: "" };
    entry.promise = postJson(url)
      .then((payload) => {
        entry.audioUrl = payload.audio_url || "";
        if (entry.audioUrl) {
          fetch(entry.audioUrl, { cache: "force-cache" }).catch(() => {});
        }
        return entry.audioUrl;
      })
      .catch((error) => {
        wordAudioCache.delete(url);
        throw error;
      });
    wordAudioCache.set(url, entry);
    return entry.promise;
  }

  function ensureWordAudio(card) {
    if (!card || !card.word_tts_url) {
      return Promise.resolve("");
    }
    if (card.audioUrl) {
      return Promise.resolve(card.audioUrl);
    }
    return prefetchWordAudio(card.word_tts_url).then((url) => {
      card.audioUrl = url;
      return url;
    });
  }

  async function playWord({ autoplay = true } = {}) {
    if (!activeCard || !activeCard.tts_ready || !activeCard.word_tts_url) {
      setStatus("当前没有可用的单词发音。", "warning");
      return;
    }
    const card = activeCard;
    const request = ++audioRequestId;
    if (!card.audioUrl) {
      setStatus("正在生成单词发音…", "loading");
    }
    try {
      const url = await ensureWordAudio(card);
      if (request !== audioRequestId || activeCard !== card || !url) {
        return;
      }
      await playUrl(url, { autoplay });
    } catch (error) {
      if (request === audioRequestId) {
        setStatus(error.message || "单词发音生成失败，请重试。", "error");
      }
    }
  }

  const POS_LABELS = {
    n: "名词",
    noun: "名词",
    v: "动词",
    verb: "动词",
    adj: "形容词",
    adjective: "形容词",
    adv: "副词",
    adverb: "副词",
    prep: "介词",
    preposition: "介词",
    conj: "连词",
    conjunction: "连词",
    pron: "代词",
    pronoun: "代词",
    det: "限定词",
    determiner: "限定词",
    num: "数词",
    numeral: "数词",
    interj: "感叹词",
    interjection: "感叹词",
    int: "感叹词",
    aux: "助动词",
    auxiliary: "助动词",
    modal: "情态动词",
    art: "冠词",
    article: "冠词",
    phr: "短语",
    phrase: "短语",
    abbr: "缩写",
    abbreviation: "缩写",
  };

  function posLabel(value) {
    const raw = (value || "").trim();
    if (!raw) {
      return "";
    }
    const key = raw.toLowerCase().replace(/\./g, "").trim();
    if (POS_LABELS[key]) {
      return POS_LABELS[key];
    }
    const parts = raw
      .split(/[\/,]/)
      .map((part) => part.trim())
      .filter(Boolean);
    const translated = parts.map((part) => {
      const normalized = part.toLowerCase().replace(/\./g, "").trim();
      return POS_LABELS[normalized] || part;
    });
    return translated.join(" / ");
  }

  function renderSenses(data) {
    sensesElement.replaceChildren();
    if (!data.senses.length) {
      const empty = document.createElement("p");
      empty.className = "word-sheet-empty";
      empty.textContent = data.warning || "暂时没有查到中文释义。";
      sensesElement.appendChild(empty);
      return;
    }

    data.senses.forEach((sense) => {
      const row = document.createElement("div");
      row.className = "word-sense";

      const pos = document.createElement("span");
      pos.className = "word-sense-pos";
      pos.textContent = posLabel(sense.pos);

      const meaning = document.createElement("span");
      meaning.className = "word-sense-meaning";
      meaning.textContent = sense.meaning || "";

      row.append(pos, meaning);
      sensesElement.appendChild(row);
    });
  }

  function resetAssess() {
    if (!assessWrap || !assessButton) {
      return;
    }
    assessWrap.hidden = true;
    assessButton.dataset.assessUrl = "";
    assessButton.dataset.word = "";
    if (assessResult) {
      assessResult.textContent = "";
      assessResult.classList.remove("is-visible");
      delete assessResult.dataset.kind;
    }
  }

  function configureAssess(data) {
    if (!assessWrap || !assessButton) {
      return;
    }
    resetAssess();
    if (!data.assessment_ready || !data.assess_url) {
      return;
    }
    assessButton.dataset.assessUrl = data.assess_url;
    assessButton.dataset.word = data.word || "";
    assessWrap.hidden = false;
  }

  function renderWord(data) {
    const word = data.word || "";
    const written = Array.isArray(data.syllables) ? data.syllables : [];
    wordElement.replaceChildren();
    if (!word) {
      return;
    }
    if (!written.length || written.join("") !== word) {
      wordElement.textContent = word;
      return;
    }
    let cursor = 0;
    written.forEach((part, index) => {
      const span = document.createElement("span");
      span.className = `word-part word-part-${index % 4}`;
      span.textContent = word.slice(cursor, cursor + part.length);
      cursor += part.length;
      wordElement.appendChild(span);
      if (index < written.length - 1) {
        const dot = document.createElement("span");
        dot.className = "word-syllable-dot";
        dot.textContent = "·";
        dot.setAttribute("aria-hidden", "true");
        wordElement.appendChild(dot);
      }
    });
  }

  function renderIPA(data) {
    ipaElement.replaceChildren();
    if (!data.ipa) {
      ipaElement.textContent = "音标未收录";
      return;
    }
    const phonetic = Array.isArray(data.phonetic_syllables)
      ? data.phonetic_syllables
      : [];
    const parts = phonetic.length
      ? phonetic.map((item) => item.ipa)
      : [data.ipa];
    const slashStart = document.createElement("span");
    slashStart.textContent = "/";
    ipaElement.appendChild(slashStart);
    parts.forEach((part, index) => {
      const span = document.createElement("span");
      span.className = `word-ipa-part word-part-${index % 4}`;
      span.textContent = part;
      ipaElement.appendChild(span);
      if (index < parts.length - 1) {
        const dot = document.createElement("span");
        dot.className = "word-ipa-dot";
        dot.textContent = "·";
        dot.setAttribute("aria-hidden", "true");
        ipaElement.appendChild(dot);
      }
    });
    const slashEnd = document.createElement("span");
    slashEnd.textContent = "/";
    ipaElement.appendChild(slashEnd);
  }

  function renderSyllables(data) {
    if (!syllablesSection || !syllableList) {
      return;
    }
    syllableList.replaceChildren();
    phonemeTileElements = [];
    syllableChipElements = [];
    syllableButtonElements = [];
    if (phonemeTiles) {
      phonemeTiles.replaceChildren();
      phonemeTiles.hidden = true;
    }
    if (phonemeHead) {
      phonemeHead.hidden = true;
    }
    if (naturalButton) {
      naturalButton.disabled = true;
    }
    if (sequenceButton) {
      sequenceButton.disabled = true;
    }

    const written = Array.isArray(data.syllables) ? data.syllables : [];
    const phonetic = Array.isArray(data.phonetic_syllables)
      ? data.phonetic_syllables
      : [];
    if ((!written.length && !phonetic.length) || !data.tts_ready) {
      syllablesSection.hidden = true;
      return;
    }
    syllablesSection.hidden = false;

    const showWritten = written.length >= 1;
    const labels = phonetic.length
      ? phonetic.map((item) => item.ipa)
      : written;
    const syllableUrls = Array.isArray(data.syllable_audio_urls)
      ? data.syllable_audio_urls
      : [];
    if (writtenSyllables) {
      writtenSyllables.replaceChildren();
      writtenSyllables.hidden = !showWritten;
      if (showWritten) {
        written.forEach((part, index) => {
          const canPlay =
            written.length === labels.length && Boolean(syllableUrls[index]);
          const chip = document.createElement(canPlay ? "button" : "span");
          chip.className = "word-syllable-chip";
          chip.textContent = part;
          if (canPlay) {
            chip.type = "button";
            chip.setAttribute("aria-label", `播放音节 ${part}`);
            chip.addEventListener("click", () => {
              void playSyllable(index);
            });
          }
          syllableChipElements.push(chip);
          writtenSyllables.appendChild(chip);
        });
      }
    }
    if (writtenHead) {
      writtenHead.hidden = !showWritten;
    }
    if (phoneticHead) {
      phoneticHead.textContent = phonetic.length ? "音标音节" : "音节";
    }

    labels.forEach((label, index) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "word-syllable";
      button.textContent = label;
      button.setAttribute("aria-label", `播放音节 ${label}`);
      button.addEventListener("click", () => {
        void playSyllable(index);
      });
      syllableButtonElements.push(button);
      syllableList.appendChild(button);
    });

    const phonemes = Array.isArray(data.phonemes) ? data.phonemes : [];
    const phonemeUrls = Array.isArray(data.phoneme_audio_urls)
      ? data.phoneme_audio_urls
      : [];
    // Static immutable files: warm the HTTP cache so a letter card starts
    // immediately when tapped.
    phonemeUrls.forEach((url) => {
      if (url) {
        fetch(url, { cache: "force-cache" }).catch(() => {});
      }
    });
    const letterCards = Array.isArray(data.letter_cards)
      ? data.letter_cards
      : [];
    const cards = letterCards.length
      ? letterCards
      : phonemes.map((phoneme, index) => ({
          letter: "",
          phoneme,
          phoneme_index: index,
        }));
    if (phonemeTiles && cards.length) {
      phonemeTiles.hidden = false;
      if (phonemeHead) {
        phonemeHead.hidden = true;
      }
      cards.forEach((card, index) => {
        const tile = document.createElement("button");
        tile.type = "button";
        const phonemeIndex = Number(card.phoneme_index);
        const hasPhoneme = Number.isInteger(phonemeIndex) && phonemeIndex >= 0;
        tile.className = `word-letter-card word-part-${index % 4}${
          hasPhoneme ? "" : " is-silent"
        }`;
        tile.dataset.phonemeIndex = hasPhoneme ? String(phonemeIndex) : "";
        tile.disabled = !hasPhoneme || !phonemeUrls[phonemeIndex];
        const letter = document.createElement("span");
        letter.className = "word-letter-card-letter";
        letter.textContent = card.letter || " ";
        const phone = document.createElement("span");
        phone.className = "word-letter-card-phone";
        phone.textContent = card.phoneme ? `/${card.phoneme}/` : "/ /";
        tile.append(letter, phone);
        if (hasPhoneme) {
          tile.setAttribute(
            "aria-label",
            `播放 ${card.letter || ""} 的音素 ${card.phoneme}`,
          );
          tile.addEventListener("click", () => {
            void playPhoneme(phonemeIndex);
          });
        } else {
          tile.setAttribute("aria-label", "不发音的字母");
        }
        phonemeTileElements.push(tile);
        phonemeTiles.appendChild(tile);
      });
    }

    if (naturalButton) {
      naturalButton.disabled = !data.natural_phonics_url || !data.tts_ready;
      naturalButton.onclick = () => {
        void playNaturalPhonics();
      };
    }
    if (sequenceButton) {
      sequenceButton.disabled = !data.syllable_sequence_url || !data.tts_ready;
      sequenceButton.onclick = () => {
        void playSyllableSequence();
      };
    }
  }

  function syllableTarget(index) {
    return syllableButtonElements[index] || syllableChipElements[index] || null;
  }

  function clearNaturalTimers() {
    naturalTimers.forEach((timer) => window.clearTimeout(timer));
    naturalTimers = [];
  }

  async function playSyllable(index) {
    naturalRunId += 1;
    clearNaturalTimers();
    if (!activeCard || !activeCard.syllable_audio_urls[index]) {
      setStatus("这个音节暂时没有可用发音。", "warning");
      return;
    }
    const card = activeCard;
    const request = ++audioRequestId;
    setLoop(false);
    setStatus("正在生成音节发音…", "loading");
    try {
      const payload = await postJson(card.syllable_audio_urls[index]);
      if (request !== audioRequestId || activeCard !== card) {
        return;
      }
      await playUrl(payload.audio_url, { autoplay: true });
    } catch (error) {
      if (request === audioRequestId) {
        setStatus(error.message || "音节发音生成失败，请重试。", "error");
      }
    }
  }

  async function playPhoneme(index) {
    naturalRunId += 1;
    clearNaturalTimers();
    if (
      !activeCard ||
      !Array.isArray(activeCard.phoneme_audio_urls) ||
      !activeCard.phoneme_audio_urls[index]
    ) {
      setStatus("这个音素暂时没有可用发音。", "warning");
      return;
    }
    const card = activeCard;
    const rate = Number(card.phoneme_rates?.[index]) || 1;
    setLoop(false);
    setStatus("");
    await playUrl(card.phoneme_audio_urls[index], {
      autoplay: true,
      rate,
    });
  }

  function playAudioAndWait(url, durationMs, rate = 1) {
    return new Promise((resolve) => {
      let finished = false;
      let timeoutId = null;
      const done = () => {
        if (finished) {
          return;
        }
        finished = true;
        if (timeoutId) {
          window.clearTimeout(timeoutId);
        }
        audio.removeEventListener("ended", done);
        audio.removeEventListener("error", done);
        resolve();
      };
      audio.addEventListener("ended", done);
      audio.addEventListener("error", done);
      timeoutId = window.setTimeout(
        done,
        Math.max(250, Number(durationMs) || 1000) + 350,
      );
      audio.pause();
      audio.loop = false;
      audio.preservesPitch = true;
      audio.webkitPreservesPitch = true;
      audio.src = url;
      audio.volume = 1;
      audio.load();
      audio.preservesPitch = true;
      audio.webkitPreservesPitch = true;
      audio.playbackRate = rate;
      audio.play().catch(done);
    });
  }

  async function playNaturalPhonics() {
    if (!activeCard || !activeCard.natural_phonics_url) {
      setStatus("这个单词暂时没有自然拼读音频。", "warning");
      return;
    }
    const card = activeCard;
    const run = ++naturalRunId;
    clearNaturalTimers();
    setLoop(false);
    setStatus("正在自然拼读…", "loading");
    try {
      const syllableUrls = Array.isArray(card.syllable_audio_urls)
        ? card.syllable_audio_urls
        : [];
      const [syllablePayloads, wordUrl] = await Promise.all([
        Promise.all(syllableUrls.map((url) => postJson(url))),
        card.word_tts_url ? ensureWordAudio(card) : Promise.resolve(""),
      ]);
      if (run !== naturalRunId || activeCard !== card) {
        return;
      }
      const wordPayload = wordUrl
        ? { audio_url: wordUrl, duration_ms: 1000 }
        : null;
      const playWordOnce = async () => {
        if (!wordPayload || !wordPayload.audio_url) {
          return;
        }
        wordElement.classList.add("is-playing");
        await playAudioAndWait(
          wordPayload.audio_url,
          wordPayload.duration_ms,
        );
        wordElement.classList.remove("is-playing");
      };
      const playPhonemeOnce = async (index) => {
        const url = card.phoneme_audio_urls?.[index];
        if (!url) {
          return;
        }
        const rate = Number(card.phoneme_rates?.[index]) || 1;
        const activeTiles = phonemeTileElements.filter(
          (tile) => tile.dataset.phonemeIndex === String(index),
        );
        activeTiles.forEach((tile) => tile.classList.add("is-playing"));
        await playAudioAndWait(url, 1000, rate);
        activeTiles.forEach((tile) => tile.classList.remove("is-playing"));
        await new Promise((resolve) => window.setTimeout(resolve, 30));
      };
      const playSyllableOnce = async (index) => {
        if (!syllablePayloads[index]) {
          return;
        }
        const chip = syllableTarget(index);
        if (chip) {
          chip.classList.add("is-playing");
        }
        await playAudioAndWait(
          syllablePayloads[index].audio_url,
          syllablePayloads[index].duration_ms,
        );
        if (chip) {
          chip.classList.remove("is-playing");
        }
        await new Promise((resolve) => window.setTimeout(resolve, 60));
      };

      // 1) Whole word first.
      await playWordOnce();
      if (run !== naturalRunId || activeCard !== card) {
        return;
      }

      // 2) For each syllable: pure phonemes, then the blended syllable.
      const groups = Array.isArray(card.syllable_phonemes)
        ? card.syllable_phonemes
        : [];
      let cursor = 0;
      if (groups.length) {
        for (let groupIndex = 0; groupIndex < groups.length; groupIndex += 1) {
          const group = groups[groupIndex];
          const groupStart = cursor;
          for (let offset = 0; offset < group.length; offset += 1) {
            if (run !== naturalRunId || activeCard !== card) {
              return;
            }
            await playPhonemeOnce(groupStart + offset);
          }
          cursor += group.length;
          if (run !== naturalRunId || activeCard !== card) {
            return;
          }
          // A one-syllable word is its own blend; the final whole-word play
          // already covers it, so avoid saying the word twice.
          if (groups.length > 1) {
            await playSyllableOnce(groupIndex);
            await new Promise((resolve) => window.setTimeout(resolve, 50));
          }
        }
      } else {
        for (
          let index = 0;
          index < (card.phoneme_audio_urls?.length || 0);
          index += 1
        ) {
          if (run !== naturalRunId || activeCard !== card) {
            return;
          }
          await playPhonemeOnce(index);
        }
        if (syllablePayloads[0]) {
          await playSyllableOnce(0);
        }
      }

      if (run !== naturalRunId || activeCard !== card) {
        return;
      }
      // 3) Whole word last.
      await playWordOnce();
      if (run === naturalRunId) {
        setStatus("");
      }
    } catch (error) {
      if (run === naturalRunId) {
        try {
          const payload = await postJson(card.natural_phonics_url);
          await playUrl(payload.audio_url, { autoplay: true });
        } catch (fallbackError) {
          setStatus(
            fallbackError.message || "自然拼读生成失败，请重试。",
            "error",
          );
        }
      }
    }
  }

  async function playSyllableSequence() {
    if (!activeCard || !activeCard.syllable_sequence_url) {
      setStatus("这个单词暂时没有可用的拼读音频。", "warning");
      return;
    }
    const card = activeCard;
    const run = ++naturalRunId;
    clearNaturalTimers();
    setLoop(false);
    setStatus("正在音节拼读…", "loading");
    try {
      const syllableUrls = Array.isArray(card.syllable_audio_urls)
        ? card.syllable_audio_urls
        : [];
      const [syllablePayloads, wordPayload] = await Promise.all([
        Promise.all(syllableUrls.map((url) => postJson(url))),
        card.word_tts_url ? postJson(card.word_tts_url) : Promise.resolve(null),
      ]);
      if (run !== naturalRunId || activeCard !== card) {
        return;
      }
      const playWordOnce = async () => {
        if (!wordPayload || !wordPayload.audio_url) {
          return;
        }
        wordElement.classList.add("is-playing");
        await playAudioAndWait(
          wordPayload.audio_url,
          wordPayload.duration_ms,
        );
        wordElement.classList.remove("is-playing");
      };

      // Whole word first.
      await playWordOnce();
      if (run !== naturalRunId || activeCard !== card) {
        return;
      }

      // Each syllable, then the whole word again.
      for (let index = 0; index < syllablePayloads.length; index += 1) {
        if (run !== naturalRunId || activeCard !== card) {
          return;
        }
        const chip = syllableTarget(index);
        if (chip) {
          chip.classList.add("is-playing");
        }
        await playAudioAndWait(
          syllablePayloads[index].audio_url,
          syllablePayloads[index].duration_ms,
        );
        if (chip) {
          chip.classList.remove("is-playing");
        }
        await new Promise((resolve) => window.setTimeout(resolve, 60));
      }
      if (run !== naturalRunId || activeCard !== card) {
        return;
      }
      await playWordOnce();
      if (run === naturalRunId) {
        setStatus("");
      }
    } catch (error) {
      if (run === naturalRunId) {
        try {
          const payload = await postJson(card.syllable_sequence_url);
          await playUrl(payload.audio_url, { autoplay: true });
        } catch (fallbackError) {
          setStatus(
            fallbackError.message || "音节拼读生成失败，请重试。",
            "error",
          );
        }
      }
    }
  }

  function renderCard(data) {
    activeCard = {
      ...data,
      audioUrl: "",
    };
    if (activeCard.tts_ready && activeCard.word_tts_url) {
      void ensureWordAudio(activeCard).catch(() => {});
    }
    renderWord(data);
    renderIPA(data);
    if (accentBadge) {
      accentBadge.textContent =
        data.transcription_label ||
        (data.accent_label || "美式").replace("式", "音");
    }
    renderSenses(data);
    configureAssess(data);
    renderSyllables(data);

    if (playButton) {
      playButton.disabled = !data.tts_ready;
    }
    if (loopButton) {
      loopButton.disabled = !data.tts_ready;
    }
    if (data.warning) {
      setStatus(data.warning, "warning");
    } else {
      setStatus("");
    }
    scroll.scrollTop = 0;
    if (data.tts_ready) {
      void playWord({ autoplay: true });
    }
  }

  async function openWord(button) {
    const cardUrl = button.dataset.wordCardUrl;
    if (!cardUrl) {
      return;
    }

    if (activeButton && activeButton !== button) {
      setWordHighlight(activeButton, false);
    }
    if (loop) {
      setLoop(false);
    }
    stopAudio();
    document.querySelectorAll("audio").forEach((player) => {
      if (player !== audio) {
        try {
          player.pause();
        } catch (_error) {
          // Ignore pause failures.
        }
      }
    });
    setStatus("正在加载单词…", "loading");
    activeButton = button;
    lastTrigger = button;
    setWordHighlight(button, true);
    activeCard = null;
    requestId += 1;
    const request = requestId;

    wordElement.textContent = button.textContent.trim();
    ipaElement.textContent = "正在加载…";
    sensesElement.replaceChildren();
    syllablesSection.hidden = true;
    if (phonemeTiles) {
      phonemeTiles.replaceChildren();
      phonemeTiles.hidden = true;
    }
    if (phonemeHead) {
      phonemeHead.hidden = true;
    }
    if (naturalButton) {
      naturalButton.disabled = true;
    }
    if (sequenceButton) {
      sequenceButton.disabled = true;
    }
    resetAssess();
    sheet.hidden = false;
    document.body.classList.add("word-sheet-open");
    window.requestAnimationFrame(() => sheet.classList.add("is-open"));
    primeAudio();
    if (closeButton) {
      closeButton.focus({ preventScroll: true });
    }

    try {
      const data = await postJson(cardUrl);
      if (request !== requestId) {
        return;
      }
      renderCard(data);
    } catch (error) {
      if (request !== requestId) {
        return;
      }
      ipaElement.textContent = "";
      sensesElement.replaceChildren();
      const message = document.createElement("p");
      message.className = "word-sheet-empty";
      message.textContent =
        error.message || "单词释义加载失败，请稍后再试。";
      sensesElement.appendChild(message);
      setStatus("", "");
    }
  }

  function closeSheet() {
    if (sheet.hidden) {
      return;
    }
    requestId += 1;
    stopAudio();
    setLoop(false);
    setWordHighlight(activeButton, false);
    activeButton = null;
    activeCard = null;
    sheet.classList.remove("is-open");
    document.body.classList.remove("word-sheet-open");
    window.setTimeout(() => {
      if (!sheet.classList.contains("is-open")) {
        sheet.hidden = true;
        if (lastTrigger && typeof lastTrigger.focus === "function") {
          lastTrigger.focus({ preventScroll: true });
        }
        lastTrigger = null;
      }
    }, 180);
  }

  document.addEventListener("click", (event) => {
    const trigger = event.target.closest("[data-word-card-url]");
    if (!trigger) {
      return;
    }
    event.preventDefault();
    const wordTtsUrl = trigger.dataset.wordTtsUrl;
    if (wordTtsUrl) {
      prefetchWordAudio(wordTtsUrl).catch(() => {});
    }
    void openWord(trigger);
  });

  sheet.querySelectorAll("[data-word-sheet-close]").forEach((control) => {
    control.addEventListener("click", closeSheet);
  });

  if (closeButton) {
    closeButton.addEventListener("click", closeSheet);
  }

  playButton.addEventListener("click", () => {
    void playWord({ autoplay: true });
  });

  if (assessButton) {
    assessButton.addEventListener("click", () => {
      audio.pause();
      setLoop(false);
    });
  }

  loopButton.addEventListener("click", () => {
    const next = !loop;
    setLoop(next);
    if (next) {
      void playWord({ autoplay: true });
    }
  });

  audio.addEventListener("error", () => {
    setStatus("音频播放失败，请重试。", "error");
  });

  audio.addEventListener("ended", () => {
    // Keep the sheet height stable; playback status is intentionally hidden.
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !sheet.hidden) {
      event.preventDefault();
      closeSheet();
    }
  });

  function onDragStart(event) {
    if (!dragHandle || scroll.scrollTop > 0) {
      return;
    }
    dragStartY = event.clientY;
    dragging = true;
    panel.style.transition = "none";
    event.currentTarget.setPointerCapture?.(event.pointerId);
  }

  function onDragMove(event) {
    if (!dragging) {
      return;
    }
    const delta = Math.max(0, event.clientY - dragStartY);
    panel.style.transform = `translateY(${delta}px)`;
  }

  function onDragEnd(event) {
    if (!dragging) {
      return;
    }
    dragging = false;
    const delta = Math.max(0, event.clientY - dragStartY);
    panel.style.transition = "";
    panel.style.transform = "";
    if (delta > 90) {
      closeSheet();
    }
  }

  const header = sheet.querySelector(".word-sheet-header");
  [dragHandle, header].forEach((surface) => {
    if (!surface) {
      return;
    }
    surface.addEventListener("pointerdown", onDragStart);
    surface.addEventListener("pointermove", onDragMove);
    surface.addEventListener("pointerup", onDragEnd);
    surface.addEventListener("pointercancel", onDragEnd);
  });
})();
