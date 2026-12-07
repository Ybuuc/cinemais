// Карта нөмірін форматтау (payment.html-дан шығарылды: CSP script-src 'self' үшін)
(() => {
  const input = document.getElementById('card-number');
  const hint = document.getElementById('card-number-help');

  if (!input || !hint) return;

  function showError(message) {
    input.setCustomValidity(message);
    input.setAttribute('aria-invalid', 'true');
    hint.textContent = message;
  }

  function formatNumber() {
    const raw = input.value;

    input.setCustomValidity('');
    input.removeAttribute('aria-invalid');

    // Не удаляем случайно введённые буквы молча.
    if (!/^[0-9 ]*$/.test(raw)) {
      showError(
        'Карта нөміріне тек 0–9 цифрларын енгізіңіз. ' +
        'Әріптер мен басқа таңбаларды өшіріңіз.'
      );
      return;
    }

    const digits = raw.replace(/ /g, '');

    if (digits.length > 16) {
      showError(
        `Карта нөмірінде 16 цифр болуы тиіс. ` +
        `Қазір ${digits.length} цифр енгізілген.`
      );
      return;
    }

    // Сохраняем положение курсора при редактировании.
    const oldCaret = input.selectionStart ?? raw.length;
    const beforeCaret = raw
      .slice(0, oldCaret)
      .replace(/ /g, '')
      .length;

    const formatted = (
      digits.match(/.{1,4}/g) || []
    ).join(' ');

    input.value = formatted;

    let caret = 0;
    let count = 0;

    while (
      caret < formatted.length &&
      count < beforeCaret
    ) {
      if (formatted[caret] !== ' ') count++;
      caret++;
    }

    input.setSelectionRange(caret, caret);

    if (digits.length > 0 && digits.length < 16) {
      showError(
        `Карта нөмірін толық енгізіңіз: ` +
        `${digits.length}/16 цифр.`
      );
    } else {
      hint.textContent = digits.length === 16
        ? '16 цифр енгізілді. Карта реквизиттері төлем кезінде тексеріледі.'
        : '16 цифр енгізіңіз. Бос орындар автоматты түрде қойылады.';
    }
  }

  input.addEventListener('input', formatNumber);

  // Backspace/Delete не должны застревать на автопробелах.
  input.addEventListener('keydown', event => {
    if (
      event.ctrlKey ||
      event.metaKey ||
      event.altKey
    ) return;

    if (
      input.selectionStart !== input.selectionEnd
    ) return;

    const caret = input.selectionStart;
    const value = input.value;

    if (!/^[0-9 ]*$/.test(value)) return;

    if (
      event.key === 'Backspace' &&
      caret > 0 &&
      value[caret - 1] === ' '
    ) {
      event.preventDefault();

      const start = Math.max(0, caret - 2);

      input.value =
        value.slice(0, start) +
        value.slice(caret);

      input.setSelectionRange(start, start);
      formatNumber();

    } else if (
      event.key === 'Delete' &&
      value[caret] === ' '
    ) {
      event.preventDefault();

      input.value =
        value.slice(0, caret) +
        value.slice(caret + 2);

      input.setSelectionRange(caret, caret);
      formatNumber();
    }
  });

  formatNumber();
})();
