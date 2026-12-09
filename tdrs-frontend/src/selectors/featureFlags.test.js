import { getFeatureYearAvailability, getFlagOrDefault } from './featureFlags'

describe('reducers/featureFlags', () => {
  describe('getFlagOrDefault', () => {
    it('returns the flag if found', () => {
      const flag = {
        feature_name: 'test',
        enabled: true,
        config: { option: '3' },
        description: 'testing',
      }
      const allFlags = [flag]
      const result = getFlagOrDefault('test', allFlags)

      expect(result).toEqual(flag)
    })

    it('returns the default if not found', () => {
      const flag = {
        feature_name: 'test',
        enabled: true,
        config: { option: '3' },
        description: 'testing',
      }
      const allFlags = [flag]
      const result = getFlagOrDefault('test2', allFlags)

      expect(result).toEqual({
        feature_name: 'test2',
        enabled: false,
        config: {},
        description: '',
      })
    })

    it('returns the default if the search array is empty', () => {
      const allFlags = []
      const result = getFlagOrDefault('test', allFlags)

      expect(result).toEqual({
        feature_name: 'test',
        enabled: false,
        config: {},
        description: '',
      })
    })
  })

  describe('getFeatureYearAvailability', () => {
    const activeFlag = {
      feature_name: 'fra_submission_years',
      enabled: true,
      config: { activeYears: [2025, 2026] },
    }

    it.each(['2025', '2026'])(
      'keeps fiscal year %s open without a scheduled removal',
      (year) => {
        expect(
          getFeatureYearAvailability('fra_submission_years', year, [activeFlag])
        ).toEqual({ isActive: true, cutoff: null })
      }
    )

    it.each([
      ['a year is absent', '2024', activeFlag],
      ['the flag is disabled', '2025', { ...activeFlag, enabled: false }],
      ['activeYears is malformed', '2025', { ...activeFlag, config: {} }],
      [
        'activeYears contains strings',
        '2025',
        { ...activeFlag, config: { activeYears: ['2025'] } },
      ],
    ])('treats the year as read-only when %s', (_description, year, flag) => {
      expect(
        getFeatureYearAvailability('fra_submission_years', year, [flag])
          .isActive
      ).toBe(false)
    })

    it('treats the year as read-only when the flag is missing', () => {
      expect(
        getFeatureYearAvailability('fra_submission_years', '2025', []).isActive
      ).toBe(false)
    })
  })
})
