import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { HighlightedTranscript } from '@/pages/DataExplorer/components/HighlightedTranscript'
import type { SpanEntityHighlight } from '@/types/events'

describe('HighlightedTranscript', () => {
  it('highlights exact start_char/end_char offsets with label and confidence', () => {
    const obs: SpanEntityHighlight[] = [
      {
        id: 1,
        label: 'UNIT',
        raw: '3104',
        canonical: '3104',
        confidence: 0.98,
        start_char: 5,
        end_char: 9,
      },
    ]

    const { container } = render(
      <HighlightedTranscript text="Unit 3104 responding" observations={obs} />,
    )

    const marks = container.querySelectorAll('mark')
    expect(marks).toHaveLength(1)
    expect(marks[0]).toHaveTextContent('3104')
    expect(screen.getByText('UNIT 98%')).toBeInTheDocument()
  })

  it('highlights entities inline via text matching when start_char/end_char are null', () => {
    const text =
      '310 Central, show me out with a motorist assist on the side of 21 near the three-way at 21 Express.'
    const obs: SpanEntityHighlight[] = [
      { id: 84574, label: 'UNIT', raw: '310', canonical: '310', confidence: null, start_char: null, end_char: null },
      { id: 84575, label: 'EVT_TYPE', raw: 'motorist assist', canonical: 'motorist assist', confidence: null, start_char: null, end_char: null },
      { id: 84576, label: 'ADDRESS', raw: '21 Express', canonical: '21 Express', confidence: null, start_char: null, end_char: null },
    ]

    const { container } = render(<HighlightedTranscript text={text} observations={obs} />)

    const marks = Array.from(container.querySelectorAll('mark'))
    expect(marks).toHaveLength(3)
    expect(marks[0]).toHaveTextContent('310')
    expect(marks[0]).toHaveTextContent('UNIT')
    expect(marks[1]).toHaveTextContent('motorist assist')
    expect(marks[1]).toHaveTextContent('EVT_TYPE')
    expect(marks[2]).toHaveTextContent('21 Express')
    expect(marks[2]).toHaveTextContent('ADDRESS')
  })

  it('matches comma-stripped NER values against punctuation in the transcript', () => {
    const text = 'Respond to Main St, 21 for assist'
    const obs: SpanEntityHighlight[] = [
      { id: 10, label: 'ADDRESS', raw: 'Main St 21', canonical: 'Main St 21', start_char: null, end_char: null },
    ]

    const { container } = render(<HighlightedTranscript text={text} observations={obs} />)

    const marks = container.querySelectorAll('mark')
    expect(marks).toHaveLength(1)
    expect(marks[0]).toHaveTextContent('Main St, 21')
    expect(marks[0]).toHaveTextContent('ADDRESS')
  })

  it('highlights duplicate entity mentions at distinct non-overlapping positions', () => {
    const text = 'Unit 310 copy, 310 enroute'
    const obs: SpanEntityHighlight[] = [
      { id: 1, label: 'UNIT', raw: '310', canonical: '310', start_char: null, end_char: null },
      { id: 2, label: 'UNIT', raw: '310', canonical: '310', start_char: null, end_char: null },
    ]

    const { container } = render(<HighlightedTranscript text={text} observations={obs} />)

    const marks = Array.from(container.querySelectorAll('mark'))
    expect(marks).toHaveLength(2)
    expect(marks[0]).toHaveTextContent('310')
    expect(marks[1]).toHaveTextContent('310')
  })

  it('does not highlight partial alphanumeric substrings like 21 inside 2145', () => {
    const text = 'Responding to 2145 Highway'
    const obs: SpanEntityHighlight[] = [
      { id: 1, label: 'LOC', raw: '21', canonical: '21', start_char: null, end_char: null },
    ]

    const { container } = render(<HighlightedTranscript text={text} observations={obs} />)

    expect(container.querySelectorAll('mark')).toHaveLength(0)
    expect(screen.getByText(text)).toBeInTheDocument()
  })

  it('renders plain text with no mark elements when highlightEnabled is false', () => {
    const text = 'Unit 3104 responding'
    const obs: SpanEntityHighlight[] = [
      {
        id: 1,
        label: 'UNIT',
        raw: '3104',
        canonical: '3104',
        confidence: 0.98,
        start_char: 5,
        end_char: 9,
      },
    ]

    const { container } = render(
      <HighlightedTranscript text={text} observations={obs} highlightEnabled={false} />,
    )

    expect(container.querySelectorAll('mark')).toHaveLength(0)
    expect(screen.getByText(text)).toBeInTheDocument()
    expect(screen.queryByText('UNIT 98%')).not.toBeInTheDocument()
  })
})
