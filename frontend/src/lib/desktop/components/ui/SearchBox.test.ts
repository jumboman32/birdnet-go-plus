import { describe, it, expect, vi, afterEach } from 'vitest';
import { fireEvent, screen } from '@testing-library/svelte';
import { renderTyped } from '../../../../test/render-helpers';
import SearchBox from './SearchBox.svelte';
afterEach(() => {
  vi.restoreAllMocks();
  localStorage.clear();
});
describe('Shared page search', () => {
  it('focuses search on analytics with Control+K and respects open dialogs', async () => {
    renderTyped(SearchBox, {
      props: { currentPage: 'analytics', showOnPages: ['analytics'], fullWidth: true },
    });
    const input = screen.getByRole('textbox');
    await fireEvent.keyDown(window, { key: 'k', ctrlKey: true });
    expect(input).toHaveFocus();
    const dialog = document.createElement('dialog');
    dialog.setAttribute('open', '');
    const button = document.createElement('button');
    dialog.append(button);
    document.body.append(dialog);
    button.focus();
    await fireEvent.keyDown(window, { key: 'k', ctrlKey: true });
    expect(button).toHaveFocus();
    dialog.remove();
  });
  it('ignores malformed history without breaking input', async () => {
    localStorage.setItem('birdnet-search-history', '{"invalid":true}');
    renderTyped(SearchBox, { props: {} });
    const input = screen.getByRole('textbox');
    await fireEvent.input(input, { target: { value: 'Blue Jay' } });
    expect(input).toHaveValue('Blue Jay');
  });
});
