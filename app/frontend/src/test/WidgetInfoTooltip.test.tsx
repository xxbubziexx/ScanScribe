import { describe, expect, it } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { WidgetInfoTooltip } from '@/pages/Insights/components/WidgetInfoTooltip'

describe('WidgetInfoTooltip', () => {
  it('does not mount tooltip content in the DOM when closed', () => {
    const { container } = render(
      <WidgetInfoTooltip
        title="Diurnal Activity Heatmap"
        description="Plots radio transmission density across a 7-day by 24-hour matrix."
        bullets={['Cell Intensity: Color saturation corresponds to volume.']}
      />,
    )

    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument()
    expect(screen.queryByText(/Plots radio transmission density/i)).not.toBeInTheDocument()
    expect(container.querySelector('.w-72')).toBeNull()
  })

  it('opens a portaled tooltip in document.body on click and dismisses on Escape or outside click', async () => {
    const user = userEvent.setup()
    const { container } = render(
      <div>
        <div data-testid="outside">Outside area</div>
        <WidgetInfoTooltip
          title="Diurnal Activity Heatmap"
          description="Plots radio transmission density across a 7-day by 24-hour matrix."
          bullets={['Cell Intensity: Color saturation corresponds to volume.']}
          align="right"
        />
      </div>,
    )

    const trigger = screen.getByRole('button', { name: /about diurnal activity heatmap/i })
    expect(trigger).toHaveAttribute('aria-expanded', 'false')

    await user.click(trigger)
    expect(trigger).toHaveAttribute('aria-expanded', 'true')

    const tooltip = screen.getByRole('tooltip')
    expect(tooltip).toBeInTheDocument()
    expect(container.contains(tooltip)).toBe(false)
    expect(document.body.contains(tooltip)).toBe(true)
    expect(screen.getByText('Diurnal Activity Heatmap')).toBeInTheDocument()
    expect(screen.getByText(/Plots radio transmission density/i)).toBeInTheDocument()
    expect(screen.getByText(/Cell Intensity/i)).toBeInTheDocument()

    // Dismiss via Escape
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument()
    expect(trigger).toHaveAttribute('aria-expanded', 'false')

    // Re-open and dismiss via outside mousedown
    await user.click(trigger)
    expect(screen.getByRole('tooltip')).toBeInTheDocument()
    fireEvent.mouseDown(screen.getByTestId('outside'))
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument()
  })
})
