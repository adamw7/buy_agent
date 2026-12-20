import { Component, input } from '@angular/core';

import type { RunDetails } from '../agent.types';

/** What a run worked with -- its model, how much of the context each answer took, the
 *  search, the pages the model read and where the time went -- in Python's words
 *  (ADR-0107). Presentation only: every sentence and label comes from the payload. */
@Component({
  selector: 'app-run-details',
  templateUrl: './run-details.html',
  styleUrl: './run-details.css',
})
export class RunDetailsPanel {
  readonly run = input.required<RunDetails>();
}
