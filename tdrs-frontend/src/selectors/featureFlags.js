export const FRA_SUBMISSION_YEARS_FEATURE_FLAG = 'fra_submission_years'

export const selectFeatureFlags = (state) => state.featureFlags?.flags || []

export const getFlagOrDefault = (searchName, allFlags = []) =>
  allFlags.find((f) => f.feature_name === searchName) || {
    feature_name: searchName,
    enabled: false,
    config: {},
    description: '',
  }

export const getFeatureYearAvailability = (searchName, year, allFlags = []) => {
  const featureFlag = getFlagOrDefault(searchName, allFlags)
  const activeYears = featureFlag.config?.activeYears
  const numericYear = Number(year)

  if (
    !featureFlag.enabled ||
    !Array.isArray(activeYears) ||
    !Number.isInteger(numericYear) ||
    !activeYears.includes(numericYear)
  ) {
    return { isActive: false, cutoff: null }
  }

  const { scheduledRemovals = [] } = featureFlag.config
  if (!Array.isArray(scheduledRemovals)) {
    return { isActive: false, cutoff: null }
  }

  let cutoff = null
  for (const removal of scheduledRemovals) {
    if (removal?.configKey !== 'activeYears') continue
    if (!Array.isArray(removal.values)) return { isActive: false, cutoff: null }
    if (!removal.values.includes(numericYear)) continue

    const effectiveAt = Date.parse(removal.effectiveAt)
    if (!Number.isFinite(effectiveAt)) return { isActive: false, cutoff: null }
    cutoff = cutoff === null ? effectiveAt : Math.min(cutoff, effectiveAt)
  }

  return { isActive: cutoff === null || Date.now() < cutoff, cutoff }
}
