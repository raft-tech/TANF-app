// cypress/reporters/custom.js

const MochaJUnitReporter = require('mocha-junit-reporter')

class CustomJUnitReporter extends MochaJUnitReporter {
  constructor(runner, options) {
    super(runner, options)
    this.options = options.reporterOptions
  }
}

module.exports = CustomJUnitReporter
