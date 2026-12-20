/* Final per-report display rows shared by the saved table and the filter worker. */
(function(root,factory) {
  if(typeof module==='object'&&module.exports)module.exports=factory(require('./app.js'));
  else root.StudyCells=factory(root.MetaSampleSizeCharts);
})(globalThis,function(Charts){
  'use strict';
  function prepare(result,registry){
    return result.map(match=>{
      const s=match.study;
      const study={};
      for(const k of ['report_id','pmid','doi','title','year','first_author_surname','author_display','quantitative_only'])study[k]=s[k];
      const trial=Charts.studyTrialIdentifiers(s,{registry});
      const presentation_rows=match.presentation_rows.map(c=>{
        const display=Charts.studyTablePresentation({...match,...c},{registry,phase_partition:c.phase_partition,presentation_cutoff:c.presentation_cutoff});
        const row={};
        for(const k of ['comparator_label','intervention_label','is_add_on','comparator_n','intervention_n','paired_arm_context','total_n'])row[k]=c[k];
        // Use the original structure for color/ordering, without embedding source records in the table.
        row.prepared_arms=[['comparator',false],['intervention',!!c.is_add_on]].map(([side,added])=>Charts.armTag(c[side+'_label'],added,c[side+'_definition']));
        row.prepared_view={group:display.group,samples:display.samples.map(({label,sample_size,breakdown,denominator_note})=>({label,sample_size,breakdown,denominator_note})),
          effects:display.effects.map(({label,value,review_needed})=>({label,value,review_needed}))};
        if(match.advanced_filter_scope)row.prepared_settings=Charts.advancedArmSettings(match,c);
        if(match.exact_comparison_pair)row.prepared_exact_ratio=c.results.some(r=>Charts.boundComparativeRatio(c.comparisons,r));
        return row;
      });
      return {study,presentation_rows,prepared_trial:{trial_label:trial.trial_label,nct_label:trial.nct_label},
        prepared_search:Charts.studyTrialSearchIndex(match,registry),prepared_is_trial:Charts.studyDesignInfo(s).is_trial,
        prepared_status:Charts.articleStatusLabel(s),prepared_design:Charts.studyDesignInfo(s).is_non_trial,prepared_abstract:Charts.abstractOnly(s)};
    });
  }
  return {prepare};
});
