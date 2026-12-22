import React from 'react'
import { Provider } from 'react-redux'
import ResourceCards from './ResourceCards'
import { render, screen } from '@testing-library/react'
import { thunk } from 'redux-thunk'

import configureStore from 'redux-mock-store'

const initialState = {
  auth: { authenticated: false, inactive: false },
}
const mockStore = configureStore([thunk])

describe('ResourceCards', () => {
  it('redirects Tribal Coding page when View Tribal Coding Instructions clicked', () => {
    const store = mockStore(initialState)

    const url = '/help/resources/tribal-tanf-coding-instructions'

    render(
      <Provider store={store}>
        <ResourceCards />
      </Provider>
    )

    const link = screen.getByRole('link', {
      name: /View Tribal TANF Coding Instructions/i,
    })
    expect(link).toHaveAttribute('href', url)
  })

  it('redirects to TDP Knowledge Center when View Knowledge Center clicked', async () => {
    const store = mockStore(initialState)

    const url = '/help/knowledge-center/'

    render(
      <Provider store={store}>
        <ResourceCards />
      </Provider>
    )

    const link = screen.getByRole('link', { name: /View Knowledge Center/i })
    expect(link).toHaveAttribute('href', url)
  })

  it('redirects to ACF Layouts page when View Layouts clicked', () => {
    const store = mockStore(initialState)

    const url = '/help/resources/transmission-file-layouts-and-edits'

    render(
      <Provider store={store}>
        <ResourceCards />
      </Provider>
    )
    const link = screen.getByRole('link', { name: /View Layouts & Edits/i })
    expect(link).toHaveAttribute('href', url)
  })

  it('redirects to ACF Form Instructions when View ACF Form Instructions clicked', () => {
    const store = mockStore(initialState)

    const url = '/help/resources/tanf-ssp-coding-instructions'

    render(
      <Provider store={store}>
        <ResourceCards />
      </Provider>
    )
    const link = screen.getByRole('link', {
      name: /View ACF Form Instructions/i,
    })
    expect(link).toHaveAttribute('href', url)
  })
})
