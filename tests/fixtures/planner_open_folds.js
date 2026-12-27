/* Tests only (#1828): the card as a user sees it who has opened every fold, so a test can reach the
   details. test_1828_simple_planner.py checks the card without this file. */
(() => {
  const K = window.DaikinPlannerCardParts.look, fold = K.fold;
  K.fold = (m, id, title, sub, body) => fold(m, id, title, sub, body, true);
})();
